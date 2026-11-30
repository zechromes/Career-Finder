"""Run one pipeline stage on its own for inspection; nothing is saved."""

import io
import re
from typing import Literal
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager

from fastapi import APIRouter, File, Form, HTTPException, UploadFile
from starlette.concurrency import run_in_threadpool

from backend import observability
from backend.evaluation import upload_benchmark, upload_check
from backend.profiles import extraction, fast_upload, structured_upload, upload
from backend.schemas.contracts import Preferences
from backend.schemas.playground import (
    BenchmarkLabels,
    GenerationPlayground,
    GenerationRequest,
    IngestionPlayground,
    IngestionProgress,
    PostRetrievalPlayground,
    PostRetrievalRequest,
    PreFilterPlayground,
    PreFilterRequest,
    QueryPlayground,
    QueryRequest,
    RetrievalPlayground,
    RetrievalRequest,
    UploadBenchmark,
    UploadPlayground,
)
from backend.search import (
    collection,
    ingestion_log,
    metadata_filter,
    post_retrieval,
    rerank,
    retrieval,
)
from backend.search import query_architect
from backend.search.embedding_text import profile_embedding_text
from backend.search.skill_years import years_sentences

router = APIRouter(prefix="/api/playground", tags=["Playground"])
MODEL_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,99}$")


@contextmanager
def _latency():
    """Yield a dict that is filled with the stage's latency when the block ends."""
    started, latency = time.perf_counter(), {}
    with observability.timings() as record:
        try:
            yield latency
        finally:
            latency.update(
                total_seconds=round(time.perf_counter() - started, 2),
                phases=[
                    dict(name=name, calls=entry["calls"], seconds=round(entry["seconds"], 2))
                    for name, entry in record.items()
                ],
            )


@router.post("/upload", response_model=UploadPlayground)
async def upload_stage(
    resume: UploadFile = File(...),
    # An OpenAI model ID to compare against the configured upload model.
    model: str | None = Form(None, pattern=r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,99}$"),
    # "fast" splits sections in code and reads them in parallel; `model` is then the
    # light model for every fast-path call, judgment included.
    # "structured" fills the RAG schema in docs/Resume_extraction_structure.md in one call.
    pipeline: Literal["current", "fast", "structured"] = Form("current"),
):
    """Read a PDF into a profile as an upload does (or with the fast or structured pipeline), then check it."""
    if not resume.filename or not resume.filename.lower().endswith(".pdf"):
        raise HTTPException(400, "Only PDF resumes are supported.")
    data = await upload.read_resume(resume)
    with _latency() as latency:
        try:
            text = await run_in_threadpool(
                extraction.extract_text_from_resume, io.BytesIO(data)
            )
            if not text:
                raise ValueError("No text could be extracted from the uploaded PDF.")
            structured = None
            if pipeline == "fast":
                profile, used = await run_in_threadpool(fast_upload.extract, text, model)
            elif pipeline == "structured":
                profile, structured, used = await run_in_threadpool(
                    structured_upload.extract, text, model
                )
            else:
                used = model or upload.upload_model_id()
                profile = await run_in_threadpool(
                    upload.classify_and_extract_resume, text, used
                )
        except upload.ResumeVerificationError as exc:
            raise HTTPException(503, str(exc)) from None
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from None
        check = upload_check.check(profile)
    return {"profile": profile, "check": check, "latency": latency, "model": used, "structured": structured}


@router.post("/upload-benchmark", response_model=UploadBenchmark)
async def upload_benchmark_stage(
    resume: UploadFile = File(...),
    section_models: list[str] = Form(..., min_length=1, max_length=6),
    repeats: int = Form(3, ge=1, le=5),
    # BenchmarkLabels as JSON; empty means label-free checks and baseline agreement only.
    labels: str = Form(""),
):
    """Run the current single call and the fast path per section model on one resume.

    shortcut: runs sequentially inside the request (minutes for several models); move to a
    background job if it needs a cancel or more resumes at once.
    """
    if not resume.filename or not resume.filename.lower().endswith(".pdf"):
        raise HTTPException(400, "Only PDF resumes are supported.")
    if any(not MODEL_ID.match(model) for model in section_models):
        raise HTTPException(422, "Section models must be model IDs.")
    try:
        label = BenchmarkLabels.model_validate_json(labels).model_dump() if labels.strip() else None
    except ValueError:
        raise HTTPException(422, "Labels are not valid.") from None
    data = await upload.read_resume(resume)
    text = await run_in_threadpool(extraction.extract_text_from_resume, io.BytesIO(data))
    if not text:
        raise HTTPException(422, "No text could be extracted from the uploaded PDF.")
    baseline_model = upload.upload_model_id()
    configs = [("current", baseline_model)] + [("fast", model) for model in dict.fromkeys(section_models)]

    def run(pipeline, model):
        with _latency() as latency:
            try:
                if pipeline == "fast":
                    profile, note = fast_upload.extract(text, model)
                else:
                    profile, note = upload.classify_and_extract_resume(text, model), model
            except Exception as exc:
                profile, note = None, f"failed: {type(exc).__name__}"
        return profile, note, latency

    runs = []
    # Repeats go round all configurations so a slow provider minute hits each one alike.
    for repeat in range(repeats):
        baseline = None
        for pipeline, model in configs:
            profile, note, latency = await run_in_threadpool(run, pipeline, model)
            if pipeline == "current":
                baseline = profile
            runs.append(dict(
                config=f"{pipeline}:{model}", repeat=repeat, ok=profile is not None, note=note,
                latency=latency,
                metrics=upload_benchmark.score(profile, label, None if pipeline == "current" else baseline)
                if profile else {},
            ))
    return dict(
        labelled=label is not None,
        configs=upload_benchmark.summarize(runs),
        runs=runs,
    )


# shortcut: one record for the whole process, so two playground ingestions at once
# would share it; key it by a client token if the playground gets concurrent users.
_progress = dict(running=False, status="", jobs=0)


@router.get("/ingestion/progress", response_model=IngestionProgress)
def ingestion_progress():
    """Status of the ingestion in flight, polled while its POST is still running."""
    return _progress


@router.post("/ingestion", response_model=IngestionPlayground)
def ingestion_stage(body: Preferences):
    """Collect jobs live from the boards, bypassing the cache. Nothing reaches a search.

    shortcut: runs inside the request (up to the collection time limit) with no
    cancel; move to a background job if runs need stopping.
    """
    # Like a real search, no location means a worldwide search.
    locations = body.locations or ["Worldwide"]
    log = ingestion_log.IngestionLog()
    messages, status = [], [""]
    _progress.update(running=True, status="Starting the job search…", jobs=0)

    def on_status(message):
        status[0] = _progress["status"] = str(message)

    def on_progress(count):
        _progress["jobs"] = count

    try:
        with _latency() as latency, ingestion_log.recording(log):
            jobs = collection.fetch_job_vacancies(
                body.queries,
                locations,
                body.platforms,
                adaptive=True,
                remote=body.work_type == "remote",
                posted_days_old=body.posted_days_old,
                on_error=lambda message: messages.append(str(message)),
                on_status=on_status,
                on_progress=on_progress,
                force_refresh=True,
                search_filters=dict(
                    exclusions=body.exclusions,
                    work_type=body.work_type,
                    seniority=body.seniority,
                ),
            )
    finally:
        _progress["running"] = False
    record = log.to_dict(len(jobs))
    import tiktoken  # installed with langchain-openai

    encoding = tiktoken.get_encoding("cl100k_base")
    vector_records = [collection.vector_record(job) for job in jobs]
    return dict(
        status=status[0],
        messages=messages,
        collected=record["collected"],
        counts=record["counts"],
        jobs=[
            dict(
                title=str(job.get("title", "")),
                company=str(job.get("company", "")),
                location=str(job.get("location", "")),
                board=str(job.get("source_platform", "")),
                posted_at=str(job.get("posted_at", "")),
                url=str(job.get("url", "")),
                description_chars=len(job.get("description") or ""),
                description=str(job.get("description") or ""),
            )
            for job in jobs
        ],
        records=[
            dict(text=text, tokens=len(encoding.encode(text)), metadata=metadata)
            for text, metadata in vector_records
        ],
        dropped=record["dropped"],
        latency=latency,
    )


@router.post("/pre-filter", response_model=PreFilterPlayground)
def pre_filter_stage(body: PreFilterRequest):
    """Normalize the user's side, build the hard Chroma `where`, and preview it per job; no model call."""
    user = metadata_filter.user_metadata(
        body.profile.model_dump() if body.profile else None,
        body.locations,
        body.work_type,
        body.posted_days_old,
    )
    clauses = metadata_filter.where_clauses(user)
    # Chroma stores no None values; a missing field matches no clause, as in the index.
    records = [{k: v for k, v in record.items() if v is not None} for record in body.records]
    reasons = metadata_filter.preview(records, clauses)
    return dict(
        user=user,
        where=metadata_filter.where(clauses),
        results=[
            dict(index=index, kept=not failed, reasons=failed)
            for index, failed in enumerate(reasons)
        ],
    )


def _weighted_queries(body):
    try:
        plan = query_architect.plan(body.profile.model_dump(), body.queries)
    except query_architect.ArchitectError as exc:
        # No fallback: in the playground a substitute would hide the failure.
        raise HTTPException(
            502, f"The query architect failed ({exc}); check the OpenAI key in Settings and try again."
        ) from None
    weights = query_architect.weighted_queries(plan)
    if not weights:
        raise HTTPException(502, "The query architect returned no usable queries; try again.")
    return [dict(text=query, weight=weight) for query, weight in weights.items()]


@router.post("/queries", response_model=QueryPlayground)
def query_stage(body: QueryRequest):
    """Build the retrieval queries and weights only; the query architect makes one live (cached) model call."""
    with _latency() as latency:
        queries = _weighted_queries(body)
    return dict(queries=queries, latency=latency)


@router.post("/retrieval", response_model=RetrievalPlayground)
def retrieval_stage(body: RetrievalRequest):
    """Rank every given job by hybrid search alone, in a throwaway index; no rerank, no seniority.

    Live OpenAI embedding calls; vectors come from the shared embedding cache when present.
    """
    jobs = [
        dict(job.model_dump(), source_platform=job.board)
        for job in body.jobs
        if job.description.strip()
    ]
    if not jobs:
        raise HTTPException(422, "None of the jobs has a description to rank.")
    with _latency() as latency, tempfile.TemporaryDirectory(
        ignore_cleanup_errors=True
    ) as directory:
        built = (
            [query.model_dump() for query in body.search_queries]
            if body.search_queries
            else _weighted_queries(body)
        )
        collection.vectorize_jobs_to_db(jobs, persist_dir=directory)
        documents = retrieval.retrieve_relevant_jobs(
            profile_embedding_text(body.profile.model_dump()),
            persist_dir=directory,
            top_k=0,
            queries=[query["text"] for query in built],
            query_weights={query["text"]: query["weight"] for query in built},
            use_rerank=False,
            where=body.where,
            with_scores=True,
        )
    return dict(
        queries=built,
        ranked=[
            dict(
                rank=position,
                title=doc.metadata.get("title", ""),
                company=doc.metadata.get("company", ""),
                location=doc.metadata.get("location", ""),
                board=doc.metadata.get("source", ""),
                url=doc.metadata.get("url", ""),
                score=doc.metadata.get("retrieval_score", 0.0),
            )
            for position, doc in enumerate(documents, 1)
        ],
        total_jobs=len(jobs),
        latency=latency,
    )


@router.post("/post-retrieval", response_model=PostRetrievalPlayground)
def post_retrieval_stage(body: PostRetrievalRequest):
    """Run the six-step funnel on Retrieval's ranked list; no search is repeated.

    Each job's indexed metadata (seniority_level, min_years_exp, focused text) is rebuilt with
    vector_record, the function a search indexes with. The cross-encoder runs locally.
    """
    from langchain_core.documents import Document

    records = {}
    for job in body.jobs:
        text, metadata = collection.vector_record(dict(job.model_dump(), source_platform=job.board))
        records.setdefault(retrieval.posting_key(metadata), Document(page_content=text, metadata=metadata))
    candidates = []
    for job in body.ranked:
        doc = records.get(retrieval.posting_key(job.model_dump()))
        if doc is None:
            raise HTTPException(422, f"Ranked job #{job.rank} is not among the given jobs; run Retrieval again.")
        candidates.append(dict(doc=doc, retrieval_rank=job.rank, retrieval_score=job.score))
    with _latency() as latency:
        rows, reranked = post_retrieval.funnel(
            candidates,
            profile_embedding_text(body.profile.model_dump()),
            body.career_level,
            body.relevant_years_experience,
            use_rerank=body.rerank and rerank.enabled(),
            pool_size=body.rerank_pool_size,
            top_k=body.top_k,
            seniority=body.seniority_penalty,
            years_rule=body.years_rule,
            profile=body.profile.model_dump(),
        )
    pool = len(candidates) if not body.rerank_pool_size else min(body.rerank_pool_size, len(candidates))
    return dict(
        ranked=[
            dict(
                rank=final,
                final_rank=final,
                retrieval_rank=row["retrieval_rank"],
                rank_delta=row["retrieval_rank"] - final,
                title=row["doc"].metadata.get("title", ""),
                company=row["doc"].metadata.get("company", ""),
                location=row["doc"].metadata.get("location", ""),
                board=row["doc"].metadata.get("source", ""),
                url=row["doc"].metadata.get("url", ""),
                score=row["retrieval_score"],
                seniority_level=row["doc"].metadata.get("seniority_level", "unknown"),
                min_years_exp=row["doc"].metadata.get("min_years_exp", -1),
                **{key: round(row[key], 4) for key in (
                    "rerank_score", "level_multiplier", "years_multiplier", "seniority_multiplier",
                    "skill_adjustment", "final_score",
                )},
                skill_matches=row["skill_matches"],
                years_sentences=years_sentences(row["doc"].metadata.get("job_description")),
            )
            for final, row in enumerate(rows, 1)
        ],
        reranked=reranked,
        pool_size=pool,
        total_jobs=len(candidates),
        unique_jobs=len({retrieval.posting_key(item["doc"].metadata) for item in candidates}),
        skill_years_jobs=sum(1 for item in candidates if item["doc"].metadata.get("skill_years", "{}") != "{}"),
        latency=latency,
    )


@router.post("/generation", response_model=GenerationPlayground)
def generation_stage(body: GenerationRequest):
    """Assess Post-Retrieval's shortlist with each chosen model, side by side; nothing is cached.

    Live calls: one shared requirement extraction per posting (OpenAI), then one assessment per
    job per model. Ollama runs locally. A model that fails is reported per job, never as a verdict.
    """
    from langchain_core.documents import Document

    from backend.cli import profile_to_context
    from backend.evaluation import providers
    from backend.evaluation.requirements import RequirementLoader
    from backend.evaluation.runtime import classify_failure

    records = {}
    for job in body.jobs:
        _, metadata = collection.vector_record(dict(job.model_dump(), source_platform=job.board))
        records.setdefault(retrieval.posting_key(metadata), metadata)
    documents = []
    for job in body.shortlist:
        metadata = records.get(retrieval.posting_key(job.model_dump()))
        if metadata is None:
            raise HTTPException(422, f"Shortlisted job #{job.rank} is not among the given jobs; run Post-Retrieval again.")
        # The full posting, as Post-Retrieval hydrates the shortlist.
        documents.append(Document(page_content=collection.posting_text(metadata) or "", metadata=metadata))
    context = profile_to_context(body.profile)
    profile = body.profile.model_dump()
    # Shared, so every model judges the same extracted requirements.
    loader = RequirementLoader()

    def run(provider):
        verdicts, started = {}, time.perf_counter()

        def failed(job, failure):
            verdicts[retrieval.posting_key(job.metadata)] = dict(error=f"{failure.category}: {failure}")

        try:
            for result in providers.evaluate_jobs(
                context,
                [Document(page_content=doc.page_content, metadata=dict(doc.metadata)) for doc in documents],
                include_all=True,
                target_roles=body.profile.preferred_domains,
                provider=provider,
                candidate_profile=profile,
                on_error=failed,
                requirement_loader=loader,
                log_jobs=False,
            ):
                verdicts[retrieval.posting_key(dict(result, url=result["apply_url"]))] = dict(
                    fit_category=result["fit_category"],
                    rationale=result["rationale"],
                    mismatch_reason=result["mismatch_reason"],
                    experience_alignment=result["experience_alignment"],
                    missing_skills=result["missing_skills"],
                )
        except Exception as exc:
            # The model could not start (missing key, Ollama not running): every job fails.
            failure = classify_failure(exc)
            for doc in documents:
                verdicts.setdefault(retrieval.posting_key(doc.metadata), dict(error=f"{failure.category}: {failure}"))
        return provider, verdicts, round(time.perf_counter() - started, 2)

    chosen = list(dict.fromkeys(body.providers))
    with _latency() as latency, ThreadPoolExecutor(max_workers=len(chosen)) as pool:
        results = list(pool.map(run, chosen))
    return dict(
        models=[
            dict(
                provider=provider,
                model_id=providers.evaluation_model_id(provider),
                seconds=seconds,
                evaluated=sum(1 for row in verdicts.values() if not row.get("error")),
                failed=sum(1 for row in verdicts.values() if row.get("error")),
            )
            for provider, verdicts, seconds in results
        ],
        jobs=[
            dict(
                rank=job.rank,
                title=doc.metadata.get("title", ""),
                company=doc.metadata.get("company", ""),
                location=doc.metadata.get("location", ""),
                url=doc.metadata.get("url", ""),
                assessments={
                    provider: verdicts.get(retrieval.posting_key(doc.metadata), dict(error="No assessment returned."))
                    for provider, verdicts, _ in results
                },
            )
            for job, doc in zip(body.shortlist, documents)
        ],
        latency=latency,
    )
