"""Cover letters come from the candidate's own resume; synthetic data, no provider calls."""

import tempfile
import unittest
from collections import defaultdict, deque
from pathlib import Path
from unittest.mock import MagicMock, patch

from fastapi.testclient import TestClient
from langchain_core.messages import AIMessage

from backend import app, runs
from backend.profiles import cover_letter
from backend.schemas.cover_letter import CoverLetterDraft
from backend.schemas.resume import ResumeProfile

RESUME = (
    "Sam Example | sam@example.test\n"
    "Data Engineer, Acme, 2023 - Present\n"
    "Built Python ETL pipelines on Airflow processing 40 million rows a day.\n"
    "Skills: Python, Airflow, SQL"
)
JOB = {
    "title": "Data Engineer",
    "company": "Example Co",
    "apply_url": "https://example.test/job/1",
    "job_description": "Python, Airflow and Kubernetes required.",
    "model_evaluations": {
        "claude": {
            "status": "complete",
            "requirement_verdicts": [
                {"requirement": "Kubernetes", "verdict": "not_met", "importance": "must_have", "job_quote": "Kubernetes"},
            ],
        }
    },
}


RESEARCH = AIMessage(
    content=[
        {"type": "server_tool_use", "id": "srv_1", "name": "web_search", "input": {"query": "Example Co"}},
        {
            "type": "text",
            "text": "- Example Co runs a streaming data platform for 200 retailers",
            "citations": [{"type": "web_search_result_location", "url": "https://example.test/about"}],
        },
    ]
)


def fake_llm(output, research=RESEARCH):
    llm = MagicMock()
    llm.bind_tools.return_value.invoke.return_value = research
    llm.with_structured_output.return_value.invoke.return_value = output
    return llm


DRAFT = {
    "name": "Sam Example",
    "contact": ["sam@example.test", "Date of birth: 1 Jan 2000"],
    "recipient": ["Example Co"],
    "subject": "Re: Data Engineer – Example Co",
    "greeting": "To whom it may concern,",
    "paragraphs": [
        "I am a **Data Engineer** drawn to Example Co's Airflow platform.",
        "At Acme I built Python ETL pipelines processing 40 million rows a day. I cut costs by 30%.",
        "",
        "Thank you for considering my application. I look forward to an interview.",
    ],
    "sign_off": "Yours sincerely",
}


def letter_prompt(llm):
    """The letter call's system and user messages, joined; checks the roles and their split."""
    (system_role, system), (user_role, user) = llm.with_structured_output.return_value.invoke.call_args.args[0]
    assert (system_role, user_role) == ("system", "human")
    assert "senior recruitment manager" in system and "<example_input>" not in system
    assert "{{" not in user and user.index("<example_output>") < user.index("ORIGINAL RESUME:\n" + RESUME[:10])
    return system + user


class CoverLetterTests(unittest.TestCase):
    def test_prompt_follows_the_guide_without_naming_it(self):
        llm = fake_llm(DRAFT)
        with patch("backend.models.evaluation_llm", return_value=llm) as create:
            letter = cover_letter.generate({"source_text": RESUME}, JOB)
        create.assert_called_once_with("claude")
        prompt = letter_prompt(llm)
        self.assertIn("40 million rows", prompt)
        self.assertIn("- [not_met] Kubernetes", prompt)
        self.assertIn("3 to 5 most important selection criteria", prompt)
        self.assertIn("Never mention salary", prompt)
        self.assertNotIn("UNSW", prompt)
        # A generic greeting is replaced and signed off "faithfully"; markup and personal
        # details are removed; a figure in neither the resume nor the posting is flagged.
        self.assertEqual(letter["greeting"], "Dear Recruitment Manager,")
        self.assertEqual(letter["sign_off"], "Yours faithfully")
        self.assertEqual(letter["contact"], ["sam@example.test"])
        self.assertEqual(len(letter["paragraphs"]), 3)
        self.assertNotIn("**", letter["paragraphs"][0])
        self.assertEqual(letter["unverified"], ["I cut costs by 30%."])

    def test_company_research_reaches_the_prompt_without_the_resume(self):
        draft = dict(DRAFT, paragraphs=["Example Co serves 200 retailers, which drew me to it."])
        llm = fake_llm(draft)
        with patch("backend.models.evaluation_llm", return_value=llm):
            letter = cover_letter.generate({"source_text": RESUME}, JOB)
        llm.bind_tools.assert_called_once_with([cover_letter.WEB_SEARCH])
        research_prompt = llm.bind_tools.return_value.invoke.call_args.args[0]
        self.assertIn("Example Co", research_prompt)
        self.assertNotIn("40 million rows", research_prompt)
        prompt = letter_prompt(llm)
        self.assertIn("COMPANY RESEARCH (from a web search):\n- Example Co runs a streaming data platform", prompt)
        self.assertEqual(letter["sources"], ["https://example.test/about"])
        # A figure taken from the research is not flagged as unverified.
        self.assertEqual(letter["unverified"], [])

    def test_failed_research_still_writes_the_letter_from_the_posting(self):
        llm = fake_llm(DRAFT)
        llm.bind_tools.return_value.invoke.side_effect = RuntimeError("web search is disabled")
        with patch("backend.models.evaluation_llm", return_value=llm):
            letter = cover_letter.generate({"source_text": RESUME}, JOB)
        prompt = letter_prompt(llm)
        self.assertIn("None available; use the posting only.", prompt)
        self.assertEqual(letter["sources"], [])
        self.assertEqual(letter["name"], "Sam Example")

    def test_named_greeting_signs_off_sincerely(self):
        for greeting, sign_off in (
            ("Dear Ms Kasirova,", "Yours sincerely"),
            ("Dear Hiring Manager,", "Yours faithfully"),
            ("Dear Sir/Madam,", "Yours faithfully"),
        ):
            with self.subTest(greeting=greeting):
                draft = cover_letter.tidy(CoverLetterDraft(greeting=greeting))
                self.assertEqual(draft.sign_off, sign_off)

    def api(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        root = Path(temporary.name)
        for patcher in (
            patch("backend.profiles.storage.PROFILES_DIR", root / "profiles"),
            patch.object(runs, "RUNS_DIR", root / "runs"),
            patch.object(runs, "RUNS", {}),
            patch.object(runs, "RUN_CONTEXTS", {}),
            patch.object(runs, "RATE_WINDOWS", defaultdict(deque)),
            patch("backend.evaluation.action_dataset.REVIEW_DATASETS_DIR", root / "datasets"),
        ):
            patcher.start()
            self.addCleanup(patcher.stop)
        client = TestClient(app.app)
        profile = ResumeProfile(name="Sam", source_text=RESUME)
        saved = client.post("/api/profiles", json={"name": "Sam", "profile": profile.model_dump()}).json()
        run_id = client.post(f"/api/profiles/{saved['id']}/searches").json()["id"]
        runs.RUNS[run_id]["recommendations"] = [dict(JOB)]
        return client, run_id

    def test_api_saves_the_letter_with_the_job_and_reports_failures(self):
        client, run_id = self.api()
        with patch("backend.models.evaluation_llm", return_value=fake_llm(DRAFT)):
            response = client.post(f"/api/searches/{run_id}/cover-letter", json={"key": JOB["apply_url"]})
        self.assertEqual(response.status_code, 200, response.text)
        snapshot = client.get(f"/api/searches/{run_id}").json()
        self.assertEqual(snapshot["recommendations"][0]["cover_letter"]["name"], "Sam Example")
        broken = MagicMock()
        broken.with_structured_output.return_value.invoke.side_effect = RuntimeError("401 authentication")
        runs.RUNS[run_id]["recommendations"][0].pop("cover_letter")
        with patch("backend.models.evaluation_llm", return_value=broken):
            failed = client.post(f"/api/searches/{run_id}/cover-letter", json={"key": JOB["apply_url"]})
        self.assertEqual(failed.status_code, 503)
        self.assertNotIn("cover_letter", runs.RUNS[run_id]["recommendations"][0])

    def test_saved_letter_downloads_as_word(self):
        import io

        from docx import Document

        client, run_id = self.api()
        url = f"/api/searches/{run_id}/cover-letter.docx"
        self.assertEqual(client.get(url, params={"key": JOB["apply_url"]}).status_code, 404)
        runs.RUNS[run_id]["recommendations"][0]["cover_letter"] = {
            **DRAFT,
            "paragraphs": ["I build Airflow pipelines."],
            "generated_at": 1_800_000_000,
        }
        response = client.get(url, params={"key": JOB["apply_url"]})
        self.assertEqual(response.status_code, 200, response.text)
        self.assertIn("Sam%20Example%20Cover%20Letter.docx", response.headers["content-disposition"])
        paragraphs = Document(io.BytesIO(response.content)).paragraphs
        text = [p.text for p in paragraphs]
        # Letter header, not the resume's: one contact detail per line, subject centred.
        self.assertEqual(text[:3], ["Sam Example", *DRAFT["contact"]])
        subject = paragraphs[text.index(DRAFT["subject"])]
        self.assertEqual(subject.alignment, 1)  # WD_ALIGN_PARAGRAPH.CENTER
        self.assertIn("I build Airflow pipelines.", text)
        self.assertEqual(text[-1], "Sam Example")


if __name__ == "__main__":
    unittest.main()
