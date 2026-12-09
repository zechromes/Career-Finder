"""Playground post-retrieval funnel: synthetic jobs, mocked cross-encoder, no search re-run."""

import tempfile
import unittest
from collections import defaultdict, deque
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient
from langchain_core.documents import Document

from backend import app as web, operator_access, runs
from backend.schemas.resume import ResumeProfile
from backend.search.matching import post_retrieval as post
from backend.search.matching.post_retrieval import funnel, seniority_multiplier


class SeniorityMultiplierTests(unittest.TestCase):
    def test_level_gap(self):
        for job, expected in (("junior", 1.0), ("intern", 1.0), ("mid", 0.55),
                              ("senior", 0.15), ("lead", 0.10), ("staff", 0.10), ("principal", 0.10)):
            self.assertEqual(seniority_multiplier(job, -1, "entry", 0), expected, job)
        # A missing or unknown level on either side never penalizes.
        for job, cand in (("unknown", "entry"), (None, "entry"), ("senior", "unknown")):
            self.assertEqual(seniority_multiplier(job, -1, cand, 0), 1.0)

    def test_years_gap_has_a_one_year_stretch(self):
        # Candidate 1 year: gap = min_years - 2.
        for years, expected in ((2, 1.0), (3, 0.55), (4, 0.20), (5, 0.20), (6, 0.10), (9, 0.10)):
            self.assertEqual(seniority_multiplier("unknown", years, "entry", 1), expected, years)
        for years in (-1, None):
            self.assertEqual(seniority_multiplier("unknown", years, "entry", 1), 1.0)
        self.assertEqual(seniority_multiplier("unknown", 9, "entry", None), 1.0)

    def test_the_lower_rule_wins(self):
        self.assertEqual(seniority_multiplier("mid", 6, "entry", 1), 0.10)
        self.assertEqual(seniority_multiplier("senior", 2, "entry", 1), 0.15)
        # Lead is one rank above senior.
        self.assertEqual(seniority_multiplier("lead", 3, "senior", 3), 0.55)

    def test_lead_staff_and_principal_titles_rank_above_senior(self):
        from backend.search.matching.preferences import explicit_level, indexed_level

        for title, level in (("Staff Engineer", "staff"), ("Lead Data Engineer", "lead"),
                             ("Tech Lead", "lead"), ("Principal Scientist", "principal"),
                             ("Senior Staff Engineer", "staff"), ("Senior Engineer", "senior"),
                             ("Head of Data", "senior"), ("Junior Analyst", "junior"),
                             ("Software Engineer", "unknown"), ("Junior to Senior Engineer", "unknown")):
            self.assertEqual(indexed_level(title), level, title)
        # The search's Seniority filter and dismissal rules still read these as senior.
        self.assertEqual(explicit_level("Staff Engineer"), "senior")


def doc(name, level="unknown", years=-1, url=None):
    return Document(page_content=f"focused {name}", metadata=dict(
        title=name, company="Example", location="Sydney", url=url or f"https://example.test/{name}",
        seniority_level=level, min_years_exp=years, job_description=f"full posting {name}"))


def candidates(*docs):
    return [dict(doc=d, retrieval_rank=rank, retrieval_score=1 / (60 + rank))
            for rank, d in enumerate(docs, 1)]


class FunnelTests(unittest.TestCase):
    def test_seniority_runs_before_the_pool_cut_so_buried_juniors_are_reranked(self):
        jobs = candidates(doc("senior a", "senior"), doc("senior b", "senior"), doc("junior c", "junior"))
        with patch.object(post.rerank, "scores", return_value=[0.0]) as scores:
            rows, reranked = funnel(jobs, "profile", "entry", 0, pool_size=1, top_k=0)
        self.assertTrue(reranked)
        # Only the junior role reached the one-job pool, scored on its focused text.
        self.assertEqual(scores.call_args.args, ("profile", ["focused junior c"]))
        self.assertEqual([row["doc"].metadata["title"] for row in rows], ["junior c"])
        self.assertEqual(rows[0]["rerank_score"], 0.5)

    def test_jobs_like_a_dismissed_one_sort_last_before_the_pool_and_shortlist_cuts(self):
        jobs = candidates(doc("dismissed role"), doc("b"), doc("c"))
        feedback = {"k": dict(reason="role", title="Dismissed role")}
        with patch.object(post.rerank, "scores", return_value=[5.0, 0.0]):
            rows, _ = funnel(jobs, "profile", "entry", 0, pool_size=2, top_k=0,
                             dismissal_feedback=feedback)
        # The top Retrieval job lost its pool slot, and the rest keep their order.
        self.assertEqual([row["doc"].metadata["title"] for row in rows], ["b", "c"])

    def test_final_score_is_rerank_times_seniority_and_the_cut_is_applied(self):
        jobs = candidates(doc("mid", "mid"), doc("entry", "entry"), doc("dup", url="https://example.test/mid/"))
        # Step 2 puts entry (1/62 x 1.0) ahead of mid (1/61 x 0.55), so scores follow that order.
        with patch.object(post.rerank, "scores", return_value=[-2.0, 4.0]) as scores:
            rows, _ = funnel(jobs, "profile", "entry", 0, pool_size=0, top_k=1)
        self.assertEqual(scores.call_args.args[1], ["focused entry", "focused mid"])
        # The trailing-slash duplicate of "mid" is dropped. mid: sigmoid(4)=0.982 x 0.55 = 0.540
        # beats entry: sigmoid(-2)=0.119 x 1.0 only when the entry match is weak.
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["doc"].metadata["title"], "mid")
        self.assertAlmostEqual(rows[0]["final_score"], 0.982 * 0.55, places=3)

    def test_a_relevant_entry_match_beats_a_senior_role_with_a_steep_rerank_drop(self):
        # Pool order is entry, senior. The cross-encoder prefers senior (3.0 vs 0.5), but
        # entry sigmoid(0.5)=0.622 beats senior sigmoid(3)=0.953 x 0.15 = 0.143.
        with patch.object(post.rerank, "scores", return_value=[0.5, 3.0]):
            rows, _ = funnel(candidates(doc("senior", "senior"), doc("entry", "entry")),
                             "profile", "entry", 0, pool_size=0, top_k=0)
        self.assertEqual([row["doc"].metadata["title"] for row in rows], ["entry", "senior"])

    def test_failed_or_disabled_rerank_falls_back_to_min_max_retrieval_scores(self):
        jobs = candidates(doc("a"), doc("b"), doc("c"))
        with patch.object(post.rerank, "scores", side_effect=RuntimeError("no model")):
            failed, reranked = funnel(jobs, "profile", "entry", 0, top_k=0)
        off, _ = funnel(jobs, "profile", "entry", 0, use_rerank=False, top_k=0)
        self.assertFalse(reranked)
        for rows in (failed, off):
            normalized = [row["rerank_score"] for row in rows]
            # Min-max of 1/61, 1/62, 1/63: best 1, worst 0, Retrieval order kept.
            self.assertEqual((normalized[0], normalized[2]), (1.0, 0.0))
            self.assertAlmostEqual(normalized[1], 0.492, places=3)

    def test_skill_rules(self):
        import json

        def skilled(name, skills, years=-1):
            item = doc(name, years=years)
            item.metadata["skill_years"] = json.dumps(skills)
            return item

        resume = dict(entry_evidence=[dict(type="job", start="2023-01", end="2024-12",
                                           hard_skills=["Aged Care"], soft_skills=[])])
        jobs = candidates(skilled("missed", {"welding": 3}), skilled("met", {"aged care": 2}),
                          skilled("silent", {}, years=6))
        # Equal rerank scores, so only the skill adjustment orders them.
        with patch.object(post.rerank, "scores", return_value=[0.0, 0.0, 0.0]):
            rows, _ = funnel(jobs, "profile", "entry", 2, top_k=0, years_rule="skill_score", profile=resume)
        by = {row["doc"].metadata["title"]: row for row in rows}
        self.assertAlmostEqual(by["met"]["skill_adjustment"], 0.1)
        self.assertAlmostEqual(by["missed"]["skill_adjustment"], -0.1)
        # No skill years: no adjustment, but the overall years still penalize: 6 vs 2 (+1) -> 0.20.
        self.assertEqual((by["silent"]["skill_adjustment"], by["silent"]["seniority_multiplier"]), (0.0, 0.20))
        self.assertEqual(rows[0]["doc"].metadata["title"], "met")

        rows, _ = funnel(jobs, "profile", "entry", 2, use_rerank=False, top_k=0,
                         years_rule="skill_penalty", profile=resume)
        by = {row["doc"].metadata["title"]: row for row in rows}
        self.assertEqual(by["met"]["seniority_multiplier"], 1.0)
        self.assertEqual(by["missed"]["seniority_multiplier"], 0.20)
        # Falls back to overall: 6 years required vs 2 (+1) -> 0.20.
        self.assertEqual(by["silent"]["seniority_multiplier"], 0.20)
        self.assertTrue(all(row["skill_adjustment"] == 0.0 for row in rows))

        # Both penalties apply: skills met (1.0) but 6 overall years vs 2 (+1) -> the stricter 0.20.
        both = candidates(skilled("met_but_long", {"aged care": 2}, years=6))
        rows, _ = funnel(both, "profile", "entry", 2, use_rerank=False, top_k=0,
                         years_rule="skill_penalty", profile=resume)
        self.assertEqual(rows[0]["seniority_multiplier"], 0.20)
        rows, _ = funnel(both, "profile", "entry", 2, use_rerank=False, top_k=0,
                         years_rule="skill_score", profile=resume)
        self.assertEqual(rows[0]["seniority_multiplier"], 0.20)
        self.assertAlmostEqual(rows[0]["skill_adjustment"], 0.1)

    def test_penalty_off_and_only_the_shortlist_is_hydrated(self):
        original = doc("senior", "senior")
        jobs = candidates(original, doc("other"))
        rows, _ = funnel(jobs, "profile", "entry", 0, use_rerank=False, top_k=1, seniority=False)
        self.assertEqual(rows[0]["seniority_multiplier"], 1.0)
        self.assertIn("full posting senior", rows[0]["doc"].page_content)
        # The caller's document is copied, not changed.
        self.assertEqual(original.page_content, "focused senior")


class PostRetrievalEndpointTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        for name, value in (("RUNS_DIR", Path(temp.name)), ("RUNS", {}), ("RATE_WINDOWS", defaultdict(deque))):
            patcher = patch.object(runs, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        # The playground is operator-only; these requests carry the operator token.
        patcher = patch.dict("os.environ", {"ADMIN_TOKEN": "synthetic-operator-token"})
        patcher.start()
        self.addCleanup(patcher.stop)
        self.client = TestClient(web.app, headers={operator_access.HEADER: "synthetic-operator-token"})

    def job(self, title):
        return dict(title=title, company="Example Co", location="Sydney NSW", board="seek",
                    posted_at="", url=f"https://example.test/{title.replace(' ', '-')}",
                    description_chars=30, description=f"{title} building Python reports.")

    def test_uses_the_retrieval_list_and_reports_every_score(self):
        jobs = [self.job("Senior Data Engineer"), self.job("Junior Data Analyst")]
        ranked = [dict(job, rank=rank, score=1 / (60 + rank))
                  for rank, job in enumerate(({k: j[k] for k in ("title", "company", "location", "board", "url")}
                                              for j in jobs), 1)]
        body = dict(profile=ResumeProfile(name="Candidate").model_dump(), jobs=jobs, ranked=ranked,
                    career_level="entry", relevant_years_experience=0)
        with patch("backend.search.matching.retrieval.retrieve_relevant_jobs") as search, patch(
            "backend.search.ingestion.collection.vectorize_jobs_to_db"
        ) as index, patch.object(post.rerank, "scores", return_value=[0.0, 0.0]), patch.object(
            post.rerank, "enabled", return_value=True
        ):
            response = self.client.post("/api/playground/post-retrieval", json=body)
        self.assertEqual(response.status_code, 200, response.text)
        search.assert_not_called()
        index.assert_not_called()
        data = response.json()
        self.assertTrue(data["reranked"])
        first, second = data["ranked"]
        # Equal rerank scores: the senior title's 0.15 moves the junior role up one place.
        self.assertEqual((first["title"], first["retrieval_rank"], first["rank_delta"]),
                         ("Junior Data Analyst", 2, 1))
        self.assertEqual((second["seniority_level"], second["seniority_multiplier"], second["rank_delta"]),
                         ("senior", 0.15, -1))
        # The two parts behind the multiplier, and step 1's count.
        self.assertEqual((second["level_multiplier"], second["years_multiplier"]), (0.15, 1.0))
        self.assertEqual(data["unique_jobs"], 2)
        for key in ("rerank_score", "skill_adjustment", "skill_matches", "final_score", "final_rank"):
            self.assertIn(key, first)
        # Synthetic postings state no skill years.
        self.assertEqual(data["skill_years_jobs"], 0)

        stale = dict(body, ranked=[dict(ranked[0], url="https://example.test/gone")])
        self.assertEqual(self.client.post("/api/playground/post-retrieval", json=stale).status_code, 422)


if __name__ == "__main__":
    unittest.main()
