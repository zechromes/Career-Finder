"""Retrieve ranked postings and apply conservative search filters."""

from backend.observability import stage
import copy
from typing import Optional
from backend.evaluation.candidate_fit import (
    posting_exceeds_candidate_level,
    experience_context,
)
from backend import models
from backend.search.matching import rerank
from backend.search.queries.hyde import HYDE_PREFIX
from backend.search.ingestion.postings import _location_matches
from backend.search.queries.query_architect import KEYWORDS_PREFIX
from backend.search.matching.ranking import fusion_scores, reciprocal_rank_fusion
from backend.search.matching.shared_index import read_scope, corpus

# top_k=-1 ("Automatic"): small pools are evaluated whole, because similarity ranking missed
# a third of the labeled strong matches at 100 on a 158-job pool; larger pools keep the top 100.
AUTO_SHORTLIST = -1
AUTO_ALL_UP_TO = 200
AUTO_LARGE_POOL_TOP_K = 100


def posting_key(metadata):
    """One key per posting: its URL, else normalized title, company and location."""
    url = (metadata.get("url") or "").strip().lower().rstrip("/")
    if url and not url.startswith("no url"):
        return url
    return "|".join(
        str(metadata.get(field, "")).strip().lower() for field in ("title", "company", "location")
    )


@stage("jobs.retrieve")
def retrieve_relevant_jobs(
    resume_context: str,
    persist_dir: str = "./vector_db",
    top_k: int = 15,
    locations: Optional[list[str]] = None,
    queries: Optional[list[str]] = None,
    candidate_profile: Optional[dict] = None,
    query_weights: Optional[dict[str, float]] = None,
    dismissal_feedback: Optional[dict] = None,
    description_years: Optional[bool] = None,
    use_rerank: Optional[bool] = None,
    where: Optional[dict] = None,
    with_scores: bool = False,
    hydrate: bool = True,
):
    """Return semantically relevant jobs that also match requested locations.

    description_years: also move down postings that state more years than the profile
    records; None reads RETRIEVAL_WEIGHTS (off by default). use_rerank: None reads RERANKER.
    where: a Chroma metadata filter; dense and BM25 search only the jobs it keeps.
    with_scores: put each job's fused RRF score in metadata["retrieval_score"] (0 if unranked).
    hydrate: False keeps the focused text as page_content, for a later reranker."""
    from langchain_chroma import Chroma
    # Open the vector store: the shared index when this search has a scope file,
    # else the search's own index. The filter limits it to the scope and `where`.
    embeddings = models.embeddings()
    scope = read_scope(persist_dir)
    settings = {}
    if scope:
        from chromadb.config import Settings

        settings["client_settings"] = Settings(anonymized_telemetry=False)
    vector_store = Chroma(
        persist_directory=scope["index_dir"] if scope else persist_dir,
        embedding_function=embeddings,
        **settings,
    )
    scoped = {"version_id": {"$in": scope["ids"]}} if scope and scope["ids"] else None
    combined = {"$and": [scoped, where]} if scoped and where else scoped or where
    search_filter = {"filter": combined} if combined else {}

    # A top_k of zero means the UI requested every relevant posting. Chroma's
    # collection count lets us retrieve the complete current search corpus.
    # An empty scope stays empty: its where must never reach other searches' postings.
    collection_count = (
        len(scope["ids"]) and len(vector_store.get(where=combined, include=[])["ids"])
        if scope and where
        else len(scope["ids"])
        if scope
        else len(vector_store.get(where=where, include=[])["ids"])
        if where
        else vector_store._collection.count()
    )
    if not collection_count:
        return []
    automatic = top_k == AUTO_SHORTLIST
    if automatic:
        # Counted before deduplication, so a pool just over the limit may hold fewer unique jobs.
        top_k = 0 if collection_count <= AUTO_ALL_UP_TO else AUTO_LARGE_POOL_TOP_K

    # Decide whether to move above-level postings down later.
    if description_years is None:
        from backend.search.matching.ranking import retrieval_weights

        description_years = bool(retrieval_weights()["description_years"])
    years, early_career = (
        experience_context(resume_context, candidate_profile)
        if candidate_profile is not None
        else (None, False)
    )
    # Titles are checked for early-career profiles; stated years for any profile with years.
    prioritize_level = candidate_profile is not None and (
        early_career or (description_years and years is not None)
    )
    # How many to fetch per query: everything when later steps may remove or reorder
    # jobs, otherwise 3x the shortlist (at least 50).
    search_k = (
        collection_count
        if top_k == 0 or locations or prioritize_level
        else min(collection_count, max(top_k * 3, 50))
    )
    # The texts to search with (default: the resume summary), without repeats or blanks.
    query_texts = list(
        dict.fromkeys(q for q in (queries or [resume_context]) if q.strip())
    )

    if not query_texts:
        return []

    # Fuse semantic and keyword rankings across the candidate’s distinct query signals.
    score_of = {}
    if queries:
        ids, documents, lexical = corpus(vector_store, scope, where)
        identity = lambda doc: (doc.metadata.get("url", ""), doc.page_content)
        index_by_identity = {
            identity(doc): index for index, doc in enumerate(documents)
        }
        rankings, weights = [], []

        for query in query_texts:
            weight = query_weights.get(query, 1.0) if query_weights is not None else 1.0
            # Keyword stacks are written for exact matching: BM25 only, without the marker.
            if query.startswith(KEYWORDS_PREFIX):
                rankings.append(lexical.rank(query.removeprefix(KEYWORDS_PREFIX), search_k))
                weights.append(weight)
                continue
            # The ad marker is not posting text, so it is not embedded.
            semantic = vector_store.similarity_search(
                query.removeprefix(HYDE_PREFIX), k=search_k, **search_filter
            )
            rankings.append(
                [
                    index_by_identity[identity(doc)]
                    for doc in semantic
                    if identity(doc) in index_by_identity
                ]
            )
            # Generated ads carry posting boilerplate that would skew BM25: dense only.
            if query.startswith(HYDE_PREFIX):
                weights.append(weight)
                continue
            rankings.append(lexical.rank(query, search_k))
            weights += [weight / 2, weight / 2]
        # Merge all rankings into one order (RRF) and keep each job's fused score.
        fusion_weights = weights if query_weights is not None else None
        ranked = reciprocal_rank_fusion(rankings, len(ids), weights=fusion_weights)
        fused = fusion_scores(rankings, weights=fusion_weights)
        score_of = {id(documents[index]): score for index, score in fused.items()}

        # "Everything" asked for: add unranked jobs at the end.
        if top_k == 0:
            ranked_set = set(ranked)
            ranked.extend(index for index in range(len(ids)) if index not in ranked_set)
        relevant_docs = [documents[index] for index in ranked]
    # No queries given: a plain vector search with the resume summary.
    else:
        relevant_docs = vector_store.similarity_search(
            resume_context, k=search_k, **search_filter
        )
    # A posting can still appear more than once if an older vector store was
    # created before ingestion deduplication was enabled. Remove duplicates at
    # retrieval time as a second line of defence.
    unique_docs = []
    seen = set()
    for document in relevant_docs:
        key = posting_key(document.metadata)
        if key not in seen:
            seen.add(key)
            unique_docs.append(document)
    relevant_docs = unique_docs
    # Keep only jobs in a requested location.
    if locations:
        filtered_docs = [
            document
            for document in relevant_docs
            if _location_matches(document.metadata.get("location", ""), locations)
        ]
        relevant_docs = filtered_docs
    # Before dismissal and seniority ordering and the shortlist cut, so they still apply.
    if rerank.enabled() if use_rerank is None else use_rerank:
        try:
            relevant_docs = rerank.rerank(
                resume_context, relevant_docs, lambda doc: doc.page_content
            )
        except Exception as exc:
            # shortcut: only logged, not shown in the run; surface it if it fails often.
            print(f"Cross-encoder rerank skipped; keeping the hybrid order: {exc}")
    # Jobs like ones the user dismissed move to the end.
    if dismissal_feedback:
        from backend.search.matching.preferences import prioritize_preferences

        relevant_docs = prioritize_preferences(relevant_docs, dismissal_feedback)
    if prioritize_level:

        def above_level(doc):
            """True when the posting is above the candidate's level (sorts it later)."""
            return posting_exceeds_candidate_level(
                doc.metadata.get("title", ""),
                doc.metadata.get("original_content")
                or doc.metadata.get("job_description")
                or doc.page_content,
                resume_context,
                candidate_profile,
                description_years,
            )

        # Stable partition keeps relevance order within each group. Advanced titles
        # move down only with stated excess years or an executive title; they
        # remain available when the shortlist has room, including top_k=0.
        if automatic and top_k:
            # Automatic's cut is an evaluation budget, not the user's choice: reorder inside
            # it, so a job ranked within the budget is never pushed out of evaluation.
            relevant_docs = sorted(relevant_docs[:top_k], key=above_level) + sorted(
                relevant_docs[top_k:], key=above_level
            )
        else:
            relevant_docs.sort(key=above_level)
    # Apply the requested evaluation budget after deduplication and level prioritization.
    if top_k:
        relevant_docs = relevant_docs[:top_k]
    # Retrieval uses focused vectors; evaluation receives the unabridged posting.
    from backend.search.ingestion.collection import posting_text

    # Copy before editing, since the documents may belong to the shared cache.
    scores = [score_of.get(id(document), 0.0) for document in relevant_docs]
    relevant_docs = copy.deepcopy(relevant_docs)
    for document, score in zip(relevant_docs, scores):
        if with_scores:
            document.metadata["retrieval_score"] = score
        full = posting_text(document.metadata) if hydrate else ""
        if full:
            document.page_content = full
    print(
        f"Retrieved {len(relevant_docs)} semantically relevant jobs from the database."
    )
    return relevant_docs
