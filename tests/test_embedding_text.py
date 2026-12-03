# Regression coverage for embedding text; fixtures and assertions document the expected behavior.
import unittest
from backend.search.matching.embedding_text import (
    profile_embedding_text,
    job_embedding_text,
    clean_job_description,
)


class EmbeddingTextTests(unittest.TestCase):
    def test_profile_omits_noise_and_favors_recent_roles(self):
        text = profile_embedding_text(
            {
                "name": "Private Name",
                "headline": "Developer",
                "profile": "Builds APIs",
                "tech_skills": ["Python"],
                "soft_skills": ["Teamwork"],
                "education": ["Private University"],
                "years_of_experience": 15,
                "career_level": "senior",
                "experience_evidence": ["private tenure"],
                "preferred_domains": ["Healthcare"],
                "work_history": [
                    "Old retail role 2001-2003",
                    "Engineer 2020-2022",
                    "Developer 2023-Present",
                    "Analyst 2018-2019",
                ],
            }
        )
        for omitted in [
            "Private Name",
            "Teamwork",
            "Private University",
            "senior",
            "private tenure",
            "Old retail",
        ]:
            self.assertNotIn(omitted, text)
        for kept in ["Developer", "Builds APIs", "Python", "Healthcare", "Analyst"]:
            self.assertIn(kept, text)
        # Check the expected behavior: profile omits noise and favors recent roles.
        self.assertLess(text.index("Developer 2023"), text.index("Engineer 2020"))

    def test_job_strips_boilerplate_but_resumes_at_requirements(self):
        text = job_embedding_text(
            {
                "title": "Engineer",
                "company": "PrivateCo",
                "location": "Sydney",
                "description": "<h2>About us</h2><p>We sell widgets.</p><h2>Responsibilities</h2><p>Build Python APIs.</p>"
                "<h2>Benefits</h2><p>Free lunch.</p><h2>Requirements</h2><p>SQL and a degree required.</p>"
                "<h2>How to apply</h2><p>Email HR.</p>",
            }
        )
        for omitted in ["PrivateCo", "Sydney", "widgets", "lunch", "Email HR"]:
            self.assertNotIn(omitted, text)
        # Check the expected behavior: job strips boilerplate but resumes at requirements.
        self.assertIn("Build Python APIs.", text)
        self.assertIn("SQL and a degree required.", text)

    def test_unstructured_description_and_inline_sections(self):
        # Check the expected behavior: unstructured description and inline sections.
        self.assertEqual(
            clean_job_description("Build APIs and use SQL."), "Build APIs and use SQL."
        )
        self.assertEqual(
            clean_job_description(
                "Benefits: Lunch\nRequirements: Python\nResponsibilities: Build APIs"
            ),
            "Python\nBuild APIs",
        )

    def test_noise_section_ends_at_unrecognised_heading(self):
        # A leading company intro must not drop sections with unfamiliar headings.
        self.assertEqual(
            clean_job_description(
                "About us\nWe are Acme.\n**Your mission**\nBuild APIs.\nTech stack:\nPython, Go"
            ),
            "**Your mission**\nBuild APIs.\nTech stack:\nPython, Go",
        )
        # Unmarked short lines are perk-list items, not headings.
        self.assertEqual(
            clean_job_description("Build APIs.\nBenefits\nFree lunch\nGym"),
            "Build APIs.",
        )
        # HTML list items inside a noise section stay dropped.
        self.assertEqual(
            clean_job_description(
                "<h3>Perks</h3><ul><li>Free lunch</li><li>Gym</li></ul>"
                "<h3>Our stack</h3><p>Python</p>"
            ),
            "Our stack\nPython",
        )

    def test_footer_runs_until_a_recognised_heading(self):
        self.assertEqual(
            clean_job_description(
                "Build APIs.\nHow to apply\nSend your CV\nNo agencies\nRequirements\nSQL"
            ),
            "Build APIs.\nSQL",
        )

    def test_offer_heading_variants_are_dropped(self):
        for heading in [
            "Why Join the Company",
            "Why join us?",
            "**Why work at Acme?**",
            "What is on offer",
            "What's on offer:",
            "What you'll get",
            "Perks",
            "Life at Acme",
            "Our culture",
            "The company",
            "Belonging",
        ]:
            with self.subTest(heading=heading):
                self.assertEqual(
                    clean_job_description(f"Build APIs.\n{heading}\nFree lunch daily."),
                    "Build APIs.",
                )

    def test_missing_fields_are_safe(self):
        # Check the expected behavior: missing fields are safe.
        self.assertEqual(profile_embedding_text({}), "")
        self.assertIn("Job title:", job_embedding_text({}))


class EmbeddingBoundaryTests(unittest.TestCase):
    def test_only_focused_text_is_stored_and_full_text_is_restored(self):
        from unittest.mock import patch, MagicMock
        from types import SimpleNamespace
        from backend.search.ingestion.collection import vectorize_jobs_to_db
        from backend.search.matching.retrieval import retrieve_relevant_jobs

        job = {
            "title": "Engineer",
            "company": "ExampleCo",
            "location": "Sydney",
            "url": "https://example.test/job",
            "source_platform": "test",
            "description": "Responsibilities:\nPython APIs\nBenefits:\nFree lunch",
        }
        chroma = MagicMock()
        create = chroma.from_documents
        modules = {
            "langchain_openai": SimpleNamespace(OpenAIEmbeddings=MagicMock()),
            "langchain_chroma": SimpleNamespace(Chroma=chroma),
        }
        with patch.dict("sys.modules", modules):
            vectorize_jobs_to_db([job], "/unused")
        document = create.call_args.kwargs["documents"][0]
        # Check the expected behavior: only focused text is stored and full text is restored.
        self.assertNotIn("ExampleCo", document.page_content)
        self.assertNotIn("Free lunch", document.page_content)
        # The full text is stored once, as job_description; original_content is rebuilt on read.
        self.assertIn("Free lunch", document.metadata["job_description"])
        self.assertNotIn("original_content", document.metadata)
        store = MagicMock()
        store._collection.count.return_value = 1
        store.similarity_search.return_value = [document]
        chroma.return_value = store
        with patch.dict("sys.modules", modules):
            result = retrieve_relevant_jobs("Technical skills: Python", "/unused")
        self.assertIn("ExampleCo", result[0].page_content)
        self.assertIn("Free lunch", result[0].page_content)
        self.assertTrue(result[0].page_content.startswith("Job Title: Engineer\nCompany: ExampleCo"))

    def test_record_stores_normalized_filter_fields(self):
        from datetime import datetime, timezone
        from backend.search.ingestion.collection import vector_record

        base = {
            "title": "Senior Data Engineer",
            "company": "ExampleCo",
            "location": "Sydney NSW 2000",
            "url": "https://example.test/job",
            "source_platform": "seek",
            "posted_at": "2026-11-20",
            "description": "Fully remote role. 5+ years of experience with Python.",
        }
        _, meta = vector_record(base)
        self.assertEqual(meta["seniority_level"], "senior")
        self.assertEqual(meta["min_years_exp"], 5)
        self.assertEqual((meta["city"], meta["country"]), ("sydney", "australia"))
        self.assertEqual(meta["work_arrangement"], "remote")
        self.assertEqual(
            meta["posted_at_ts"], int(datetime(2026, 11, 20, tzinfo=timezone.utc).timestamp())
        )
        # Unstated values are marked unknown, never guessed; a mixed-level title is unknown.
        _, unknown = vector_record(
            dict(
                base,
                title="Junior to Mid Analyst",
                location="Remote",
                posted_at="",
                description="Reporting work.",
            )
        )
        self.assertEqual(
            [unknown[key] for key in ("seniority_level", "min_years_exp", "city", "posted_at_ts")],
            ["unknown", -1, "", -1],
        )
        self.assertEqual(unknown["country"], "")
        # A named AU city wins over a suburb; the country is filled only when the label supports it.
        places = {
            "Sydney, NSW, Australia": ("sydney", "australia"),
            "Osborne Park, Perth WA": ("perth", "australia"),
            "Greater Sydney Area": ("sydney", "australia"),
            "Osborne Park WA": ("osborne park", "australia"),
            "London, United Kingdom": ("london", "united kingdom"),
            "London": ("london", ""),
            "Perth, Scotland": ("perth", ""),
        }
        for location, expected in places.items():
            _, record = vector_record(dict(base, location=location))
            self.assertEqual((record["city"], record["country"]), expected, location)


if __name__ == "__main__":
    unittest.main()
