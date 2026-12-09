# The playground runs one stage on its own and never creates a run or writes files.
import io
from collections import defaultdict, deque
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient
from PIL import Image
import tiktoken

from backend import app as web, operator_access, runs
from backend.profiles import extraction, structured_upload, upload
from backend.schemas.resume import ResumeProfile
from backend.search.ingestion import collection, ingestion_log
from backend.search.queries.query_architect import HydeAd, QueryPlan, SkillCluster

PLAN = QueryPlan(
    hyde_ads=[HydeAd(track="Data", query="Data ad")],
    skill_groups=[SkillCluster(name="Data", skills=["Python", "SQL"])],
    keyword_queries=["Python SQL"],
)


def pdf():
    data = io.BytesIO()
    Image.new("RGB", (200, 200), "white").save(data, format="PDF")
    return data.getvalue()


class PlaygroundTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        # Query building is one model call: mocked, with its cache in separate temporary storage.
        cache = tempfile.TemporaryDirectory()
        self.addCleanup(cache.cleanup)
        for patcher in (
            patch("backend.search.queries.query_architect._generate", return_value=PLAN),
            patch("backend.search.queries.query_architect.HYDE_QUERY_CACHE_DIR", Path(cache.name)),
        ):
            patcher.start()
            self.addCleanup(patcher.stop)
        # A fresh rate-limit window keeps these requests from counting against other tests.
        for name, value in (
            ("RUNS_DIR", Path(self.temp.name)),
            ("RUNS", {}),
            ("RATE_WINDOWS", defaultdict(deque)),
        ):
            patcher = patch.object(runs, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        # The playground is operator-only; these requests carry the operator token.
        patcher = patch.dict("os.environ", {"ADMIN_TOKEN": "synthetic-operator-token"})
        patcher.start()
        self.addCleanup(patcher.stop)
        self.client = TestClient(
            web.app, headers={operator_access.HEADER: "synthetic-operator-token"}
        )

    def test_upload_returns_profile_and_check_without_a_run(self):
        profile = ResumeProfile(
            name="Candidate",
            tech_skills=["Python", "Kubernetes"],
            source_text="Candidate. Skills: Python",
        )
        with patch.object(
            extraction, "extract_text_from_resume", return_value="Candidate. Skills: Python"
        ), patch.object(
            structured_upload, "extract", return_value=(profile, None, "configured-model")
        ) as structured:
            response = self.client.post(
                "/api/playground/upload",
                files={"resume": ("resume.pdf", pdf(), "application/pdf")},
            )
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["profile"]["name"], "Candidate")
        self.assertEqual(response.json()["check"]["skills_not_in_resume"], ["Kubernetes"])
        self.assertEqual(response.json()["model"], "configured-model")
        # Without a chosen model the structured pipeline uses the configured upload model.
        self.assertEqual(structured.call_args.args, ("Candidate. Skills: Python", None))
        self.assertEqual((runs.RUNS, list(runs.RUNS_DIR.iterdir())), ({}, []))

    def test_upload_can_compare_a_lighter_model(self):
        profile = ResumeProfile(name="Candidate", source_text="Candidate")
        with patch.object(extraction, "extract_text_from_resume", return_value="Candidate"), patch.object(
            structured_upload, "extract", return_value=(profile, None, "gpt-4o-mini")
        ) as classify:
            chosen = self.client.post(
                "/api/playground/upload",
                files={"resume": ("resume.pdf", pdf(), "application/pdf")},
                data={"model": "gpt-4o-mini"},
            )
            rejected = self.client.post(
                "/api/playground/upload",
                files={"resume": ("resume.pdf", pdf(), "application/pdf")},
                data={"model": "gpt-4o-mini; rm -rf /"},
            )
        self.assertEqual(chosen.status_code, 200, chosen.text)
        self.assertEqual(chosen.json()["model"], "gpt-4o-mini")
        self.assertEqual(classify.call_args.args, ("Candidate", "gpt-4o-mini"))
        self.assertEqual(rejected.status_code, 422)
        self.assertEqual(classify.call_count, 1)
        with patch.object(extraction, "extract_text_from_resume", return_value="Candidate"), patch.object(
            structured_upload, "extract", return_value=(profile, None, "ollama/qwen2.5")
        ):
            local = self.client.post(
                "/api/playground/upload",
                files={"resume": ("resume.pdf", pdf(), "application/pdf")},
                data={"model": "ollama/qwen2.5"},
            )
        self.assertEqual(local.status_code, 200, local.text)

    def test_upload_can_run_the_fast_pipeline(self):
        from backend.profiles import fast_upload

        profile = ResumeProfile(name="Candidate", source_text="Candidate")
        with patch.object(extraction, "extract_text_from_resume", return_value="Candidate"), patch.object(
            fast_upload, "extract", return_value=(profile, {"name": "Candidate"}, "fast pipeline: 3 sections")
        ) as fast, patch.object(structured_upload, "extract") as single:
            response = self.client.post(
                "/api/playground/upload",
                files={"resume": ("resume.pdf", pdf(), "application/pdf")},
                data={"pipeline": "fast", "model": "gpt-4o-mini"},
            )
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["model"], "fast pipeline: 3 sections")
        self.assertEqual(response.json()["structured"], {"name": "Candidate"})
        self.assertEqual(fast.call_args.args, ("Candidate", "gpt-4o-mini"))
        single.assert_not_called()

    def test_upload_can_run_the_structured_pipeline(self):
        from backend.profiles import structured_upload
        from backend.schemas.resume import StructuredResume

        result = StructuredResume.model_validate({
            "candidate_id": None,
            "name": "Alex Example",
            "filters": {
                "career_level": "graduate", "relevant_domain_years": 0.0,
                "internship_or_placement_months": 6, "total_work_years": 1.5,
                "highest_education": "bachelors", "industries": [], "locations": [],
                "work_authorization": None,
            },
            "retrieval": {
                "target_titles": ["Graduate Data Analyst"],
                "primary_hard_skills": ["Python", "SQL"], "secondary_hard_skills": ["Excel", "SQL"],
                "soft_skills": [],
            },
            "evaluation_context": {
                "profile_summary": "Graduate analyst.",
                "experience_caveats": ["Internship only."],
                "evidence": [
                    {"title": "Data Intern", "organization": "Example Co", "type": "internship",
                     "start": "2024-01", "end": "2024-06", "is_paid_relevant": False,
                     "hard_skills": ["SQL"], "soft_skills": [], "highlights": ["Built SQL reports."]},
                    {"title": "Datathon", "organization": None, "type": "competition",
                     "start": "2023-05", "end": None, "is_paid_relevant": False,
                     "hard_skills": ["Python"], "soft_skills": ["Teamwork"], "highlights": ["Won second place."]},
                ],
                "education": [{"degree": "Bachelor of Science", "field_of_study": "Statistics",
                               "institution": "Example University", "start": None, "end": "2023-11"}],
                "certifications": [], "languages": [{"language": "English", "proficiency": "native"}],
            },
        })
        text = "Data Intern Example Co Python SQL"
        with patch.object(extraction, "extract_text_from_resume", return_value=text), patch.object(
            upload, "validate_resume_document"
        ), patch.object(extraction, "structured_output", return_value=result) as call:
            response = self.client.post(
                "/api/playground/upload",
                files={"resume": ("resume.pdf", pdf(), "application/pdf")},
                data={"pipeline": "structured", "model": "gpt-4o-mini"},
            )
        self.assertEqual(response.status_code, 200, response.text)
        body = response.json()
        self.assertEqual(body["structured"]["filters"]["career_level"], "graduate")
        self.assertIn("counts only the documented dates of `is_paid_relevant` roles", call.call_args.args[2])
        self.assertNotIn("<example_resume>", call.call_args.args[2])
        # The one-shot example comes first in the user message, then the resume.
        self.assertTrue(call.call_args.args[3].endswith(f"<resume>\n{text}\n</resume>"))
        profile = body["profile"]
        self.assertEqual(profile["name"], "Alex Example")
        self.assertEqual(profile["work_history"], ["Data Intern | Example Co | January 2024 – June 2024 | Built SQL reports."])
        self.assertEqual(profile["education"], ["Bachelor of Science, Statistics | Example University | November 2023"])
        self.assertEqual(profile["tech_skills"], ["Python", "SQL", "Excel"])
        self.assertEqual((profile["years_of_experience"], profile["total_years_experience"]), (0.0, 2))
        self.assertEqual([e["type"] for e in profile["entry_evidence"]], ["internship", "hackathon"])
        self.assertEqual({s["heading"] for s in profile["sections"]}, {"Competitions", "Languages"})
        self.assertEqual(profile["preferred_domains"], ["Graduate Data Analyst"])
        # Search queries come from the query architect only, not from extraction.
        self.assertEqual((profile["skill_groups"], profile["keyword_queries"]), ([], []))
        self.assertNotIn("semantic_queries", call.call_args.args[2])
        self.assertNotIn("bm25_queries", call.call_args.args[2])

    def test_upload_reports_a_non_resume(self):
        with patch.object(extraction, "extract_text_from_resume", return_value="Invoice"), patch.object(
            structured_upload, "extract", side_effect=ValueError("Not a resume.")
        ):
            response = self.client.post(
                "/api/playground/upload",
                files={"resume": ("resume.pdf", pdf(), "application/pdf")},
            )
        self.assertEqual((response.status_code, response.json()["detail"]), (422, "Not a resume."))

    def test_upload_benchmark_runs_baseline_and_each_section_model(self):
        from backend.profiles import fast_upload

        text = "Analyst 2024 Python SQL"
        baseline = ResumeProfile(career_level="entry", years_of_experience=1, tech_skills=["Python", "SQL"], source_text=text)
        fast = baseline.model_copy(update=dict(career_level="junior", tech_skills=["Python"]))

        def fast_extract(_, model):
            if model == "broken-model":
                raise RuntimeError("provider down")
            return fast, None, f"fast pipeline: 2 sections with {model}"

        with patch.object(extraction, "extract_text_from_resume", return_value=text), patch.object(
            structured_upload, "extract", return_value=(baseline, None, "baseline-model")
        ), patch.object(fast_upload, "extract", side_effect=fast_extract):
            response = self.client.post(
                "/api/playground/upload-benchmark",
                files={"resume": ("resume.pdf", pdf(), "application/pdf")},
                data={
                    "section_models": ["light-model", "broken-model"],
                    "repeats": "2",
                    "labels": '{"career_level": "junior", "tech_skills": ["python", "Excel"]}',
                },
            )
            rejected = self.client.post(
                "/api/playground/upload-benchmark",
                files={"resume": ("resume.pdf", pdf(), "application/pdf")},
                data={"section_models": ["bad model; rm"]},
            )
        self.assertEqual(response.status_code, 200, response.text)
        body = response.json()
        self.assertTrue(body["labelled"])
        self.assertEqual(len(body["runs"]), 6)
        rows = {row["config"]: row for row in body["configs"]}
        self.assertEqual(list(rows)[0], f"structured:{upload.upload_model_id()}")
        light = rows["fast:light-model"]
        self.assertEqual(light["success_rate"], 1.0)
        self.assertEqual(light["metrics"]["level_correct"], 1.0)
        self.assertEqual(light["metrics"]["skill_recall"], 0.5)
        self.assertEqual(light["metrics"]["agrees_level"], 0.0)
        self.assertEqual(light["metrics"]["skill_jaccard"], 0.5)
        # A provider failure is recorded as a failed run, never a scored one.
        self.assertEqual(rows["fast:broken-model"]["success_rate"], 0.0)
        self.assertEqual(body["runs"][2]["note"], "failed: RuntimeError")
        self.assertEqual(rejected.status_code, 422)
        self.assertEqual((runs.RUNS, list(runs.RUNS_DIR.iterdir())), ({}, []))

    def test_ingestion_reports_kept_and_dropped_jobs_live(self):
        kept = dict(
            title="Analyst",
            company="B",
            location="Sydney",
            url="https://jobs.example/1",
            source_platform="linkedin",
            description="Text",
        )

        def collect(*args, **kwargs):
            self.assertTrue(kwargs["force_refresh"])
            ingestion_log.collected("linkedin", 2)
            stale = dict(title="Old role", company="A", source_platform="linkedin")
            ingestion_log.drop(stale, "filter", "posted too long ago")
            kwargs["on_status"]("Adaptive collection finished: 1 eligible postings")
            kwargs["on_error"]("LinkedIn rate-limited the request (HTTP 429).")
            from backend.observability import collection_step

            with collection_step("filter_cards"):
                pass
            return [kept]

        with patch.object(collection, "fetch_job_vacancies", side_effect=collect):
            response = self.client.post(
                "/api/playground/ingestion",
                json={"queries": ["Analyst"], "locations": ["Sydney"], "platforms": ["linkedin"]},
            )
        body = response.json()
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(body["collected"], {"linkedin": 2})
        self.assertEqual(body["jobs"][0]["description_chars"], 4)
        # The record a real search would embed and store in ChromaDB for the kept job.
        text, metadata = collection.vector_record(kept)
        tokens = len(tiktoken.get_encoding("cl100k_base").encode(text))
        self.assertEqual(body["records"], [{"text": text, "tokens": tokens, "metadata": metadata}])
        self.assertEqual(body["records"][0]["metadata"]["source"], "linkedin")
        self.assertEqual(body["dropped"][0]["reason"], "posted too long ago")
        self.assertIn("1 eligible", body["status"])
        self.assertEqual(len(body["messages"]), 1)
        self.assertEqual(list(runs.RUNS_DIR.iterdir()), [])
        # Every named step inside collection is timed, without LangSmith.
        phases = {phase["name"]: phase for phase in body["latency"]["phases"]}
        self.assertEqual(phases["jobs.filter_cards"]["calls"], 1)
        self.assertGreaterEqual(body["latency"]["total_seconds"], 0)

    def test_ingestion_progress_is_readable_while_collecting(self):
        seen = []

        def collect(*args, **kwargs):
            kwargs["on_status"]("Collection round 3/30: seek — collecting another batch.")
            kwargs["on_progress"](12)
            seen.append(self.client.get("/api/playground/ingestion/progress").json())
            return []

        with patch.object(collection, "fetch_job_vacancies", side_effect=collect):
            self.client.post(
                "/api/playground/ingestion", json={"queries": ["Analyst"], "platforms": ["seek"]}
            )
        self.assertEqual(
            seen,
            [dict(running=True, status="Collection round 3/30: seek — collecting another batch.", jobs=12)],
        )
        after = self.client.get("/api/playground/ingestion/progress").json()
        self.assertFalse(after["running"])

    def test_no_location_searches_worldwide_like_a_real_search(self):
        with patch.object(collection, "fetch_job_vacancies", return_value=[]) as collect:
            response = self.client.post(
                "/api/playground/ingestion", json={"queries": ["Analyst"], "platforms": ["linkedin"]}
            )
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(collect.call_args.args[1], ["Worldwide"])

    def job(self, number, description="Build data pipelines in Python."):
        return dict(
            title=f"Data Engineer {number}",
            company="Example Co",
            location="Sydney",
            board="seek",
            posted_at="",
            url=f"https://example.test/{number}",
            description_chars=len(description),
            description=description,
        )

    def test_retrieval_ranks_jobs_like_a_real_search_without_a_run(self):
        from langchain_core.documents import Document
        from backend.search.matching import retrieval

        profile = ResumeProfile(name="Candidate", tech_skills=["Python"])
        ranked = [
            Document(
                page_content="Full posting",
                metadata=dict(title="Data Engineer 2", company="Example Co", retrieval_score=0.02,
                              location="Sydney", source="seek", url="https://example.test/2"),
            )
        ]
        # Without given queries the architect builds them (mocked, so no model call).
        with patch.object(collection, "vectorize_jobs_to_db") as index, patch.object(
            retrieval, "retrieve_relevant_jobs", return_value=ranked
        ) as retrieve:
            response = self.client.post(
                "/api/playground/retrieval",
                json=dict(
                    profile=profile.model_dump(),
                    queries=["Data Engineer"],
                    jobs=[self.job(1, description=" "), self.job(2)],
                ),
            )
        self.assertEqual(response.status_code, 200, response.text)
        body = response.json()
        # Jobs without a description are left out, as in a real search.
        self.assertEqual([job["url"] for job in index.call_args.args[0]], ["https://example.test/2"])
        self.assertEqual(index.call_args.args[0][0]["source_platform"], "seek")
        # Plain hybrid search over every job: no rerank, no seniority step, scores returned.
        kwargs = retrieve.call_args.kwargs
        self.assertEqual((kwargs["top_k"], kwargs["use_rerank"], kwargs["with_scores"]), (0, False, True))
        self.assertNotIn("candidate_profile", kwargs)
        self.assertEqual(body["ranked"][0]["score"], 0.02)
        self.assertIn("Job ad: Data ad", [query["text"] for query in body["queries"]])
        self.assertEqual(
            (body["total_jobs"], body["ranked"][0]["rank"], body["ranked"][0]["url"]),
            (1, 1, "https://example.test/2"),
        )
        self.assertEqual((runs.RUNS, list(runs.RUNS_DIR.iterdir())), ({}, []))

    def test_query_architect_failure_is_reported_not_replaced(self):
        with patch("backend.search.queries.query_architect._generate", side_effect=TimeoutError()):
            response = self.client.post(
                "/api/playground/queries",
                json=dict(profile=ResumeProfile(name="Candidate").model_dump(), queries=["Data Engineer"]),
            )
        self.assertEqual(response.status_code, 502)
        self.assertIn("query architect", response.json()["detail"])

    def test_queries_stage_builds_queries_without_ranking(self):
        from backend.search.matching import retrieval

        profile = ResumeProfile(name="Candidate", tech_skills=["Python"], entry_evidence=[
            dict(entry="Analyst | Example Co", type="job", hard_skills=["Python", "SQL"])])
        with patch.object(retrieval, "retrieve_relevant_jobs") as retrieve:
            response = self.client.post(
                "/api/playground/queries",
                json=dict(profile=profile.model_dump(), queries=["Data Engineer"]),
            )
        self.assertEqual(response.status_code, 200, response.text)
        body = response.json()
        retrieve.assert_not_called()
        self.assertEqual(sorted(q["text"] for q in body["queries"]),
                         ["Data: Python, SQL", "Job ad: Data ad", "Keywords: Python SQL"])
        self.assertAlmostEqual(sum(q["weight"] for q in body["queries"]), 1.0)
        self.assertIn("total_seconds", body["latency"])

    def test_retrieval_searches_the_given_queries_without_rebuilding(self):
        from backend.search.matching import retrieval

        given = [dict(text="Edited query", weight=0.7), dict(text="Python", weight=0.3)]
        with patch.object(collection, "vectorize_jobs_to_db"), patch.object(
            retrieval, "retrieve_relevant_jobs", return_value=[]
        ) as retrieve, patch("backend.search.queries.query_architect._generate") as ads:
            response = self.client.post(
                "/api/playground/retrieval",
                json=dict(
                    profile=ResumeProfile(name="Candidate").model_dump(),
                    queries=["Data Engineer"],
                    jobs=[self.job(1)],
                    search_queries=given,
                ),
            )
        self.assertEqual(response.status_code, 200, response.text)
        ads.assert_not_called()
        self.assertEqual(retrieve.call_args.kwargs["queries"], ["Edited query", "Python"])
        self.assertEqual(
            retrieve.call_args.kwargs["query_weights"], {"Edited query": 0.7, "Python": 0.3}
        )
        self.assertEqual(response.json()["queries"], given)

    def test_retrieval_needs_a_job_with_a_description(self):
        response = self.client.post(
            "/api/playground/retrieval",
            json=dict(
                profile=ResumeProfile(name="Candidate").model_dump(),
                queries=["Data Engineer"],
                jobs=[self.job(1, description="")],
            ),
        )
        self.assertEqual(response.status_code, 422)


if __name__ == "__main__":
    unittest.main()
