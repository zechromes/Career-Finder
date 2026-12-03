"""Fast resume intake: section split and assembly into the structured schema; no model calls."""

import unittest
from unittest.mock import patch

from backend.profiles import fast_upload, structured_upload, upload
from backend.schemas.resume import (
    ResumeProfile,
    StructuredEducation,
    StructuredEvidence,
    StructuredFilters,
    StructuredJudgment,
    StructuredResume,
    StructuredRetrieval,
    StructuredSection,
)

RESUME = """Alex Example
alex@example.test | Sydney

PROFESSIONAL SUMMARY
Analyst who builds Python reporting.

Work Experience
Data Analyst | Example Co | March 2024 – Present
Built Python dashboards.

Projects:
Job tracker | Personal | 2025
Python and SQL.

Education
Bachelor of Computing | Example University | 2020 – 2023

Technical Skills
Python, SQL
"""


class SplitTests(unittest.TestCase):
    def test_known_headings_split_the_resume_in_order(self):
        sections = fast_upload.split_sections(RESUME)
        self.assertEqual(
            [(heading, kind) for heading, kind, _ in sections],
            [
                ("PROFESSIONAL SUMMARY", "summary"),
                ("Work Experience", "experience"),
                ("Projects", "other"),
                ("Education", "education"),
                ("Technical Skills", "skills"),
            ],
        )
        self.assertIn("Built Python dashboards.", sections[1][2])

    def test_singular_and_plural_headings_both_count(self):
        for line, kind in [
            ("EXPERIENCES", "experience"),
            ("LANGUAGE", "other"),
            ("Relevant Projects", "other"),
            ("Skill", "skills"),
        ]:
            self.assertEqual(fast_upload.heading_kind(line), kind, line)

    def test_entry_lines_and_names_are_not_headings(self):
        for line in [
            "Python Developer",
            "ACME PTY LTD",
            "Data Analyst | Example Co",
            "Experience with large datasets.",
            "Skills 2024",
        ]:
            self.assertIsNone(fast_upload.heading_kind(line), line)


def judgment():
    return StructuredJudgment(
        candidate_id=None,
        name="Alex Example",
        filters=StructuredFilters(
            career_level="junior", relevant_domain_years=1.0, internship_or_placement_months=0,
            total_work_years=1.0, highest_education="bachelors", industries=[], locations=["Sydney"],
            work_authorization=None,
        ),
        retrieval=StructuredRetrieval(
            target_titles=["Data Analyst"], primary_hard_skills=["Python", "SQL"],
            secondary_hard_skills=[], soft_skills=[],
        ),
        profile_summary="Analyst who builds Python reporting.",
        experience_caveats=[],
    )


def part(**fields):
    return StructuredSection(**{"evidence": [], "education": [], "certifications": [], "languages": [], **fields})


def evidence(title, type_):
    return StructuredEvidence(
        title=title, organization="Example Co", type=type_, start="2024-03", end="present",
        is_paid_relevant=type_ == "job", hard_skills=["Python"], soft_skills=[], highlights=[],
    )


class ExtractTests(unittest.TestCase):
    def run_extract(self, validate=None, section=None):
        def read_section(model, heading, body):
            if section:
                return section(heading)
            if heading == "Work Experience":
                return part(evidence=[evidence("Data Analyst", "job")])
            if heading == "Education":
                return part(education=[StructuredEducation(
                    degree="Bachelor of Computing", field_of_study=None,
                    institution="Example University", start="2020", end="2023",
                )])
            return part(evidence=[evidence("Job tracker", "project")])

        with patch.object(upload, "validate_resume_document", side_effect=validate), patch.object(
            fast_upload, "read_section", side_effect=read_section
        ) as reads, patch.object(fast_upload, "judge", return_value=judgment()) as judge:
            profile, structured, described = fast_upload.extract(RESUME, "light-model")
        return profile, structured, described, judge, reads

    def test_sections_assemble_into_the_structured_schema(self):
        profile, structured, described, judge, reads = self.run_extract()
        # The same output the structured call gives: valid StructuredResume JSON and its profile.
        result = StructuredResume.model_validate(structured)
        self.assertEqual(
            [e.title for e in result.evaluation_context.evidence], ["Data Analyst", "Job tracker"]
        )
        self.assertEqual(result.evaluation_context.education[0].institution, "Example University")
        self.assertEqual(result.retrieval.primary_hard_skills, ["Python", "SQL"])
        self.assertEqual(profile, structured_upload.to_profile(result, RESUME))
        self.assertEqual(profile.work_history, ["Data Analyst | Example Co | March 2024 – Present"])
        self.assertEqual((profile.name, profile.career_level), ("Alex Example", "junior"))
        # Only content sections are read; summary and skills reach the model through the judge.
        self.assertEqual(
            [c.args[1] for c in reads.call_args_list], ["Work Experience", "Projects", "Education"]
        )
        self.assertEqual(judge.call_args.args, ("light-model", RESUME))
        self.assertIn("3 sections with light-model", described)

    def test_a_non_resume_is_rejected(self):
        with self.assertRaises(ValueError):
            self.run_extract(validate=ValueError("not a resume"))

    def test_a_provider_failure_is_reported_like_the_single_call(self):
        def fails(heading):
            raise TimeoutError("provider timeout")

        with self.assertRaises(upload.ResumeVerificationError):
            self.run_extract(section=fails)

    def test_no_model_uses_the_configured_upload_model(self):
        with patch.object(upload, "upload_model_id", return_value="configured-model"), patch.object(
            upload, "validate_resume_document"
        ), patch.object(fast_upload, "read_section", return_value=part()), patch.object(
            fast_upload, "judge", return_value=judgment()
        ) as judge:
            fast_upload.extract(RESUME)
        self.assertEqual(judge.call_args.args[0], "configured-model")

    def test_unsplittable_text_falls_back_to_the_structured_call(self):
        fallback = ResumeProfile(name="Alex Example")
        with patch.object(
            fast_upload.structured_upload, "extract", return_value=(fallback, {"name": "Alex"}, "model")
        ) as single:
            profile, structured, described = fast_upload.extract("One paragraph with no headings.", "light-model")
        self.assertEqual((profile, structured), (fallback, {"name": "Alex"}))
        self.assertEqual(single.call_args.args, ("One paragraph with no headings.", "light-model"))
        self.assertIn("sections not found", described)


if __name__ == "__main__":
    unittest.main()
