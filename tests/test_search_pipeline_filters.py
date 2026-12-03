"""Characterize the search pipeline's post-collection filters and CSV export merge."""

import copy
import json
import time
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from langchain_core.documents import Document

from backend import runs
from backend.evaluation import orchestration
from backend.profiles import service as profiles_service
from backend.search.ingestion import collection
from backend.search.matching import retrieval
from backend.search import service as search_service


class SearchPipelineFilterTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name) / "test"
        self.path.mkdir()
        old = {
            "jobId": "old",
            "title": "Developer",
            "company": "Example",
            "location": "Sydney",
            "apply_url": "https://example.test/old",
            "score": 8,
            "fit_category": "strong_match",
            "model_evaluations": {},
        }
        run = {
            "id": "test",
            "created_at": time.time(),
            "status": "complete",
            "phase": 4,
            "profile": {"name": "Synthetic"},
            "recommendations": [copy.deepcopy(old)],
            "excluded_recommendations": [],
            "evaluation_errors": [],
        }
        for name, value in [
            ("RUNS_DIR", Path(temp.name)),
            ("RUNS", {"test": run}),
            ("RUN_CONTEXTS", {"test": "Synthetic candidate"}),
            ("ACTIVE_WORKERS", set()),
            ("DELETING", set()),
            ("UNSAVED", {}),
        ]:
            p = patch.object(runs, name, value)
            p.start()
            self.addCleanup(p.stop)
        p = patch.object(profiles_service, "save_completed_search_profile")
        p.start()
        self.addCleanup(p.stop)
        self.options = {
            "queries": ["Analyst"],
            "locations": ["Sydney"],
            "platforms": ["linkedin"],
            "remote": False,
            "posted_days_old": 7,
            "top_k": 50,
            "persist_dir": str(self.path / "vectors"),
            "append": True,
        }

    def job(self, n, **fields):
        return {
            "url": f"https://example.test/{n}",
            "title": "Analyst",
            "company": "Example",
            "location": "Sydney",
            "description": "Python required",
            "source_platform": "linkedin",
            **fields,
        }

    def run_search(self, postings):
        doc = Document(page_content="Python", metadata=self.job(0))
        with patch.object(
            collection, "fetch_job_vacancies", return_value=postings
        ), patch.object(collection, "vectorize_jobs_to_db") as index, patch.object(
            retrieval, "retrieve_relevant_jobs", return_value=[doc]
        ), patch.object(orchestration, "evaluate_jobs", return_value=[]):
            search_service.execute_job_search("test", None, self.options)
        return index.call_args.args[0] if index.called else None

    def dropped(self):
        log = json.loads((self.path / "ingestion.json").read_text())
        return {(row["title"], row["reason"]) for row in log["searches"][-1]["dropped"]}

    def test_exclusion_terms_match_title_or_company_case_insensitively(self):
        self.options["exclusions"] = ["ACME", "  "]
        kept = self.run_search(
            [
                self.job(1, title="Analyst at acme"),
                self.job(2, company="Acme Corp"),
                self.job(3),
            ]
        )
        self.assertEqual([job["url"] for job in kept], ["https://example.test/3"])
        self.assertEqual(
            self.dropped(),
            {("Analyst at acme", "excluded term"), ("Analyst", "excluded term")},
        )

    def test_padded_exclusion_term_is_not_stripped_in_the_pipeline(self):
        # Unlike filters.filter_reason, the pipeline lowercases without stripping.
        self.options["exclusions"] = [" acme "]
        kept = self.run_search([self.job(1, company="Acme")])
        self.assertEqual(len(kept), 1)

    def test_work_type_filter_drops_other_arrangements(self):
        self.options["work_type"] = "remote"
        kept = self.run_search(
            [self.job(1, work_type="remote"), self.job(2, work_type="hybrid"), self.job(3)]
        )
        self.assertEqual([job["url"] for job in kept], ["https://example.test/1"])
        self.assertIn(("Analyst", "work arrangement does not match"), self.dropped())

    def test_explicit_seniority_filter_drops_other_levels(self):
        self.options["seniority"] = "junior"
        kept = self.run_search(
            [self.job(1, title="Junior Analyst"), self.job(2, title="Senior Analyst")]
        )
        self.assertEqual([job["title"] for job in kept], ["Junior Analyst"])
        self.assertEqual(
            self.dropped(), {("Senior Analyst", "seniority does not match")}
        )

    def test_auto_seniority_keeps_every_level(self):
        kept = self.run_search(
            [self.job(1, title="Junior Analyst"), self.job(2, title="Senior Analyst")]
        )
        self.assertEqual(len(kept), 2)

    def test_append_merges_previous_csv_and_drops_duplicate_identities(self):
        (self.path / "retrieved_jobs.csv").write_text(
            "url,title,company,location\n"
            "https://example.test/1?utm_source=x,Analyst,Example,Sydney\n"
            "https://example.test/old,Developer,Example,Sydney\n",
            encoding="utf-8",
        )
        self.run_search([self.job(1), self.job(2)])
        import pandas as pd

        frame = pd.read_csv(self.path / "retrieved_jobs.csv")
        self.assertEqual(
            list(frame["url"]),
            [
                "https://example.test/1?utm_source=x",
                "https://example.test/old",
                "https://example.test/2",
            ],
        )
        self.assertNotIn("description", frame.columns)


if __name__ == "__main__":
    unittest.main()
