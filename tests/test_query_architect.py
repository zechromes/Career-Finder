"""Playground query architect: limits enforced in code, weights, caching, BM25-only stacks.

Synthetic profile, mocked model call, temporary cache; the retrieval test uses a real local
Chroma with fake embeddings.
"""

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from langchain_core.documents import Document

from backend.search.queries import query_architect as qa
from backend.search.matching.retrieval import retrieve_relevant_jobs

PROFILE = dict(
    name="Private Name",
    source_text="Private resume text",
    career_level="entry",
    years_of_experience=1,
    preferred_domains=["Suggested Role"],
    tech_skills=["PyTorch", "OpenCV", "Vue", "Cursor"],
    entry_evidence=[
        dict(entry="Vision | Personal", type="project", summary="Train image models.",
             hard_skills=["PyTorch", "OpenCV", "Python"]),
        dict(entry="Web | Example Co", type="internship", summary="Build Vue dashboards.",
             hard_skills=["Vue", "TypeScript"]),
    ],
)

RAW = qa.QueryPlan(
    hyde_ads=[
        qa.HydeAd(track="CV", query="Graduate Computer Vision Engineer, 0–2 years of experience. PyTorch and OpenCV."),
        qa.HydeAd(track="Web", query="Junior Frontend Developer. Vue and TypeScript."),
        qa.HydeAd(track="ML", query="ML Engineer with 5+ years of production experience."),
        qa.HydeAd(track="Extra", query="A fourth ad."),
    ],
    skill_groups=[
        # Repeats and blanks go; Python stays though no entry names it (a foundational skill).
        qa.SkillCluster(name="Computer vision", skills=["PyTorch", "OpenCV", "Python", "PyTorch", " "]),
        qa.SkillCluster(name="Over the cap", skills=["PyTorch", "OpenCV", "Python", "Vue", "TypeScript", "SQL"]),
        qa.SkillCluster(name="Frontend", skills=["Vue", "TypeScript"]),
        qa.SkillCluster(name="Empty", skills=[" "]),
        qa.SkillCluster(name="Fifth", skills=["Excel"]),
    ],
    keyword_queries=["PyTorch OpenCV Python", " ", "Vue TypeScript"],
)


class PlanTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        cache = patch.object(qa, "HYDE_QUERY_CACHE_DIR", Path(temp.name))
        cache.start()
        self.addCleanup(cache.stop)

    def test_limits_are_enforced_and_private_fields_never_sent(self):
        with patch.object(qa, "_generate", return_value=RAW) as generate:
            result = qa.plan(PROFILE, ["Computer Vision Engineer", "Frontend Developer"])
        sent = json.loads(generate.call_args.args[0])
        self.assertEqual(sent["preferred_domains"], ["Computer Vision Engineer", "Frontend Developer"])
        self.assertEqual((sent["career_level"], sent["relevant_years_experience"]), ("entry", 1))
        self.assertNotIn("Private", generate.call_args.args[0])
        # "0–2 years" counts by its minimum, so it fits; 5+ years does not; at most three ads.
        self.assertEqual([ad.track for ad in result.hyde_ads], ["CV", "Web", "Extra"])
        self.assertEqual([g.name for g in result.skill_groups], ["Computer vision", "Over the cap", "Frontend", "Fifth"])
        self.assertEqual(result.skill_groups[0].skills, ["PyTorch", "OpenCV", "Python"])
        self.assertEqual(len(result.skill_groups[1].skills), 5)
        self.assertEqual(result.keyword_queries, ["PyTorch OpenCV Python", "Vue TypeScript"])

    def test_the_prompt_asks_for_the_exact_format_across_industries(self):
        self.assertIn('"keyword_queries": [', qa.SYSTEM)
        self.assertIn("across any industry or profession", qa.SYSTEM)
        # BM25 keeps "computer-vision" as one token, so keyword lines must use spaces.
        rules = qa.SYSTEM.split("3. ROLE-ALIGNED KEYWORD STACKS")[1]
        self.assertIn('NOT "computer-vision"', rules.split("Output valid JSON")[0])
        self.assertEqual(set(qa.QueryPlan.model_fields), {"hyde_ads", "skill_groups", "keyword_queries"})
        self.assertEqual(set(qa.HydeAd.model_fields), {"track", "query"})

    def test_results_are_cached_by_their_inputs(self):
        with patch.object(qa, "_generate", return_value=RAW) as generate:
            first = qa.plan(PROFILE, ["Frontend Developer"])
            second = qa.plan(PROFILE, ["Frontend Developer"])
            qa.plan(PROFILE, ["Data Analyst"])
        self.assertEqual(first, second)
        self.assertEqual(generate.call_count, 2)

    def test_a_failed_call_raises_instead_of_falling_back(self):
        with patch.object(qa, "_generate", side_effect=TimeoutError("slow")):
            with self.assertRaises(qa.ArchitectError):
                qa.plan(PROFILE, ["Frontend Developer"])

    def test_each_family_gets_a_third_split_evenly(self):
        weights = qa.weighted_queries(qa.QueryPlan(
            hyde_ads=[qa.HydeAd(track="A", query="ad one"), qa.HydeAd(track="B", query="ad two")],
            skill_groups=[qa.SkillCluster(name="CV", skills=["PyTorch", "OpenCV"])],
            keyword_queries=["PyTorch OpenCV", "Vue TypeScript", "SQL Python"],
        ))
        self.assertAlmostEqual(weights["Job ad: ad one"], 1 / 6)
        self.assertAlmostEqual(weights["CV: PyTorch, OpenCV"], 1 / 3)
        self.assertAlmostEqual(weights["Keywords: SQL Python"], 1 / 9)
        self.assertAlmostEqual(sum(weights.values()), 1)


class Embeddings:
    def __init__(self):
        self.queries = []

    def embed_documents(self, texts):
        return [[float("Vue" in text), 1.0] for text in texts]

    def embed_query(self, text):
        self.queries.append(text)
        return self.embed_documents([text])[0]


class KeywordStackRetrievalTests(unittest.TestCase):
    def test_keyword_stacks_are_searched_by_bm25_only(self):
        from langchain_chroma import Chroma

        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        embeddings = Embeddings()
        docs = [
            Document(page_content=text, metadata=dict(url=f"https://example.test/{n}", title=str(n)))
            for n, text in enumerate(["Vue dashboards", "PyTorch OpenCV vision models"])
        ]
        Chroma.from_documents(docs, embeddings, persist_directory=temp.name)
        with patch("langchain_openai.OpenAIEmbeddings", return_value=embeddings):
            ranked = retrieve_relevant_jobs(
                "profile", temp.name, top_k=1, queries=["Keywords: PyTorch OpenCV"],
                query_weights={"Keywords: PyTorch OpenCV": 1.0}, use_rerank=False, with_scores=True,
            )
        # with_scores carries the fused RRF score: one ranking at weight 1, first place = 1/61.
        self.assertAlmostEqual(ranked[0].metadata["retrieval_score"], 1 / 61)
        # No dense call was made, and the marker word itself is not searched.
        self.assertEqual(embeddings.queries, [])
        self.assertEqual([doc.metadata["title"] for doc in ranked], ["1"])


if __name__ == "__main__":
    unittest.main()
