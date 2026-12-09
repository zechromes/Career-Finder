"""Playground generation stage: every chosen model assesses the shortlist; providers are mocked."""

import os
import tempfile
import unittest
from collections import defaultdict, deque
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from backend import app as web, operator_access, runs
from backend.evaluation import providers
from backend.evaluation.runtime import EvaluationFailure
from backend.schemas.resume import ResumeProfile


class OllamaProviderTests(unittest.TestCase):
    def test_ollama_uses_the_local_openai_compatible_api(self):
        with patch.dict(os.environ, {"OLLAMA_EVALUATION_MODEL": "llama-test:3b"}):
            llm = providers.create_evaluation_llm("ollama")
            self.assertEqual(providers.evaluation_model_id("ollama"), "llama-test:3b")
        self.assertEqual(llm.model_name, "llama-test:3b")
        self.assertEqual(str(llm.openai_api_base), "http://localhost:11434/v1")

    def test_searches_are_never_offered_ollama(self):
        self.assertNotIn("ollama", {row["value"] for row in providers.evaluation_model_options()})


class GenerationEndpointTests(unittest.TestCase):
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

    def body(self, providers_chosen):
        jobs = [dict(title=title, company="Example Co", location="Sydney NSW", board="seek", posted_at="",
                     url=f"https://example.test/{index}", description_chars=30,
                     description=f"{title} building Python reports.")
                for index, title in enumerate(("Junior Data Analyst", "Senior Data Engineer"), 1)]
        shortlist = [dict(rank=rank, score=0.5, **{k: job[k] for k in ("title", "company", "location", "board", "url")})
                     for rank, job in enumerate(jobs, 1)]
        return dict(profile=ResumeProfile(name="Candidate").model_dump(), jobs=jobs, shortlist=shortlist,
                    providers=providers_chosen)

    def test_each_model_assesses_the_shortlist_and_failures_stay_failures(self):
        seen = {}

        def evaluate(context, jobs, provider, on_error, requirement_loader, **_):
            seen[provider] = ([job.page_content for job in jobs], requirement_loader)
            if provider == "ollama":
                raise ConnectionError("connection refused")
            results = []
            for job in jobs:
                if provider == "gpt" and "Senior" in job.metadata["title"]:
                    on_error(job, EvaluationFailure("invalid_output", "Assessment failed validation."))
                    continue
                results.append(dict(apply_url=job.metadata["url"], title=job.metadata["title"],
                                    company=job.metadata["company"], location=job.metadata["location"],
                                    fit_category="strong_match" if provider == "claude" else "review",
                                    rationale="Synthetic rationale.", mismatch_reason="",
                                    experience_alignment="meets", missing_skills=[]))
            return results

        with patch.object(providers, "evaluate_jobs", side_effect=evaluate):
            response = self.client.post("/api/playground/generation", json=self.body(["claude", "gpt", "ollama"]))
        self.assertEqual(response.status_code, 200, response.text)
        data = response.json()
        # The full posting is assessed, and every model shares one requirement extraction.
        self.assertIn("Job Title: Junior Data Analyst", seen["claude"][0][0])
        self.assertIs(seen["claude"][1], seen["gpt"][1])
        models = {row["provider"]: row for row in data["models"]}
        self.assertEqual((models["claude"]["evaluated"], models["claude"]["failed"]), (2, 0))
        self.assertEqual((models["gpt"]["evaluated"], models["gpt"]["failed"]), (1, 1))
        self.assertEqual((models["ollama"]["evaluated"], models["ollama"]["failed"]), (0, 2))
        junior, senior = data["jobs"]
        self.assertEqual(junior["assessments"]["claude"]["fit_category"], "strong_match")
        self.assertEqual(senior["assessments"]["gpt"]["fit_category"], None)
        self.assertIn("invalid_output", senior["assessments"]["gpt"]["error"])
        self.assertTrue(junior["assessments"]["ollama"]["error"])

    def test_a_stale_shortlist_is_rejected(self):
        body = self.body(["claude"])
        body["shortlist"][0]["url"] = "https://example.test/gone"
        with patch.object(providers, "evaluate_jobs") as evaluate:
            response = self.client.post("/api/playground/generation", json=body)
        self.assertEqual(response.status_code, 422)
        evaluate.assert_not_called()


if __name__ == "__main__":
    unittest.main()
