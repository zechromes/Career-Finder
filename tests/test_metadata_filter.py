"""Pre-Retrieval hard pre-filter: user normalization, Chroma `where`, synthetic data, no live calls."""

import json
import tempfile
import unittest
from collections import defaultdict, deque
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient
from langchain_core.documents import Document

from backend import app as web, operator_access, runs
from backend.search.matching import metadata_filter as mf
from backend.search.matching.retrieval import retrieve_relevant_jobs

NOW = 1_800_000_000
DAY = 86400


def record(location="Sydney NSW, Australia", city="sydney", country="australia",
           arrangement="hybrid", posted=NOW - DAY, **extra):
    return dict(location=location, city=city, country=country, work_arrangement=arrangement,
                posted_at="2027-01-14", posted_at_ts=posted, seniority_level="senior",
                min_years_exp=8, **extra)


class UserMetadataTests(unittest.TestCase):
    def test_uses_ingestion_rules_for_place_arrangement_and_dates(self):
        user = mf.user_metadata(
            dict(years_of_experience=2.7, career_level="junior"),
            ["Sydney NSW, Australia", "sydney", "Remote", "Melbourne"],
            "on-site", 7, now=NOW,
        )
        # "sydney" alone implies Australia, so it is the same place; "Remote" is no place.
        self.assertEqual(user["places"], [dict(city="sydney", country="australia"),
                                          dict(city="melbourne", country="australia")])
        self.assertEqual(user["work_arrangement"], "on-site")
        self.assertEqual(user["posted_after_ts"], NOW - 7 * DAY)
        self.assertEqual((user["years_exp"], user["target_seniority"]), (2, "junior"))

    def test_no_preferences_build_no_filter(self):
        user = mf.user_metadata(None, [], "any", 0, now=NOW)
        self.assertEqual(user["work_arrangement"], "unknown")
        self.assertEqual((user["years_exp"], user["target_seniority"]), (None, "unknown"))
        self.assertIsNone(mf.where(mf.where_clauses(user)))

    def test_seniority_and_years_never_reach_the_filter(self):
        user = mf.user_metadata(dict(years_of_experience=1, career_level="junior"),
                                ["Sydney"], "remote", 30, now=NOW)
        text = json.dumps(mf.where(mf.where_clauses(user)))
        self.assertNotIn("seniority", text)
        self.assertNotIn("years", text)


class PreviewTests(unittest.TestCase):
    def test_only_a_stated_mismatch_drops_unknowns_stay(self):
        user = mf.user_metadata(None, ["Sydney NSW, Australia"], "hybrid", 7, now=NOW)
        records = [
            record(),
            record(location="Australia", city="", arrangement="unknown", posted=-1),
            record(location="Perth WA", city="perth"),
            record(arrangement="remote", posted=NOW - 30 * DAY),
        ]
        self.assertEqual(mf.preview(records, mf.where_clauses(user)), [
            [],
            [],
            ["location (Perth WA)"],
            ["work arrangement (remote)", "freshness (2027-01-14)"],
        ])

    def test_any_listed_place_keeps_the_job(self):
        user = mf.user_metadata(None, ["Sydney", "Perth"], "any", 0, now=NOW)
        records = [record(), record(city="perth"), record(city="melbourne")]
        kept = [not reasons for reasons in mf.preview(records, mf.where_clauses(user))]
        self.assertEqual(kept, [True, True, False])

    def test_remote_job_elsewhere_in_the_country_survives_a_city_filter(self):
        from backend.search.ingestion.locations import place

        self.assertEqual(place("Australia (Remote)"), ("", "australia"))
        user = mf.user_metadata(None, ["Sydney"], "any", 0, now=NOW)
        records = [
            record(location="Melbourne VIC (Remote)", city="melbourne", arrangement="remote"),
            record(location="Remote", city="", country="", arrangement="remote"),
            record(location="London, UK (Remote)", city="london", country="united kingdom",
                   arrangement="remote"),
            record(location="Melbourne VIC", city="melbourne"),
        ]
        kept = [not reasons for reasons in mf.preview(records, mf.where_clauses(user))]
        self.assertEqual(kept, [True, True, False, False])


class PreFilterEndpointTests(unittest.TestCase):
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

    def test_returns_user_metadata_where_and_per_job_outcome(self):
        response = TestClient(web.app, headers={operator_access.HEADER: "synthetic-operator-token"}).post("/api/playground/pre-filter", json=dict(
            locations=["Sydney"], work_type="remote", posted_days_old=0,
            records=[record(arrangement="remote"), record(arrangement="hybrid")],
        ))
        self.assertEqual(response.status_code, 200, response.text)
        body = response.json()
        self.assertEqual(body["user"]["work_arrangement"], "remote")
        self.assertIsNone(body["user"]["posted_after_ts"])
        self.assertEqual(body["where"]["$and"][1],
                         {"work_arrangement": {"$in": ["remote", "unknown"]}})
        self.assertEqual([r["kept"] for r in body["results"]], [True, False])
        self.assertEqual(body["results"][1]["reasons"], ["work arrangement (hybrid)"])


class Embeddings:
    def embed_documents(self, texts):
        return [self.embed_query(text) for text in texts]

    def embed_query(self, text):
        return [float("Python" in text), float("SQL" in text), 0.1]


class RetrievalWhereTests(unittest.TestCase):
    def test_dense_and_bm25_search_only_eligible_jobs(self):
        from langchain_chroma import Chroma

        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        docs = [
            Document(page_content=f"Python SQL {name}", metadata=dict(
                url=f"https://example.test/{name}", title=name, company="Example",
                location="Sydney", work_arrangement=arrangement))
            for name, arrangement in (("a", "remote"), ("b", "unknown"), ("c", "hybrid"))
        ]
        with patch("langchain_openai.OpenAIEmbeddings", return_value=Embeddings()):
            Chroma.from_documents(docs, Embeddings(), persist_directory=temp.name)
            where = {"work_arrangement": {"$in": ["remote", "unknown"]}}
            kept = retrieve_relevant_jobs("Python", temp.name, top_k=0, queries=["Python"],
                                          where=where, use_rerank=False)
            everything = retrieve_relevant_jobs("Python", temp.name, top_k=0, queries=["Python"],
                                                use_rerank=False)
        # top_k=0 appends every corpus job, so "c" would appear if BM25's corpus held it.
        self.assertEqual(sorted(doc.metadata["title"] for doc in kept), ["a", "b"])
        self.assertEqual(len(everything), 3)


if __name__ == "__main__":
    unittest.main()
