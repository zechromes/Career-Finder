"""Fast resume intake: section split, employment years and assembly; no model calls."""

import unittest
from datetime import date
from unittest.mock import patch

from backend.profiles import fast_upload, upload
from backend.schemas.resume import ProfileJudgment, ResumeProfile, SectionEntry, SkillsExtraction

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


def entry(text, type_="job", start="", end=""):
    return SectionEntry(entry=text, type=type_, start=start, end=end, hard_skills=["Python"])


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


class YearsTests(unittest.TestCase):
    today = date(2026, 11, 19)

    def test_overlapping_jobs_count_once_and_projects_not_at_all(self):
        entries = [
            entry("A", start="2023-01", end="2023-12"),
            entry("B", start="2023-07", end="2024-06"),
            entry("Side project", type_="project", start="2020-01", end="2022-12"),
        ]
        self.assertEqual(fast_upload.employment_years(entries, self.today), 1.5)

    def test_present_runs_to_today_and_missing_dates_are_unknown(self):
        self.assertEqual(
            fast_upload.employment_years([entry("A", start="2025-12", end="present")], self.today),
            1.0,
        )
        self.assertIsNone(fast_upload.employment_years([entry("A", end="2024-01")], self.today))
        self.assertEqual(fast_upload.employment_years([], self.today), 0.0)


class ExtractTests(unittest.TestCase):
    def run_extract(self, validate=None, section=None):
        def read_section(model, heading, kind, body):
            if section:
                return section(heading)
            if kind == "experience":
                return [entry("Data Analyst | Example Co | March 2024 – Present", start="2024-03", end="2025-02")]
            if kind == "education":
                return [entry("Bachelor of Computing | Example University | 2020 – 2023", "education")]
            return [entry("Job tracker | Personal | 2025", "project")]

        judgment = ProfileJudgment(name="Alex Example", career_level="junior", preferred_domains=["Data Analyst"],
                                   years_of_experience=0)
        with patch.object(upload, "validate_resume_document", side_effect=validate), patch.object(
            fast_upload, "read_section", side_effect=read_section
        ), patch.object(
            fast_upload, "read_skills", return_value=SkillsExtraction(tech_skills=["Python", "SQL"])
        ), patch.object(fast_upload, "judge", return_value=judgment) as judge:
            profile, described = fast_upload.extract(RESUME, "light-model")
        return profile, described, judge

    def test_sections_assemble_into_the_usual_profile(self):
        profile, described, judge = self.run_extract()
        self.assertIsInstance(profile, ResumeProfile)
        self.assertEqual(profile.work_history, ["Data Analyst | Example Co | March 2024 – Present"])
        self.assertEqual(profile.education, ["Bachelor of Computing | Example University | 2020 – 2023"])
        self.assertEqual([s.heading for s in profile.sections], ["Projects"])
        self.assertEqual(profile.tech_skills, ["Python", "SQL"])
        # Evidence is keyed by the entry text it was read with, so retrieval can join it.
        self.assertEqual(profile.entry_evidence[0].entry, profile.work_history[0])
        # Dates are kept so per-skill years can be computed later.
        self.assertEqual((profile.entry_evidence[0].start, profile.entry_evidence[0].end), ("2024-03", "2025-02"))
        # Relevant years are the model's judgment; total paid years are counted by code.
        self.assertEqual((profile.years_of_experience, profile.total_years_experience), (0, 1))
        self.assertEqual((profile.name, profile.career_level), ("Alex Example", "junior"))
        self.assertEqual(profile.source_text, RESUME)
        # One light model reads every section and makes the judgment call too.
        self.assertEqual(judge.call_args.args, ("light-model", RESUME, ["Python", "SQL"]))
        self.assertIn("3 sections with light-model", described)

    def test_a_non_resume_is_rejected(self):
        with self.assertRaises(ValueError):
            self.run_extract(validate=ValueError("not a resume"))

    def test_a_provider_failure_is_reported_like_the_single_call(self):
        def fails(heading):
            raise TimeoutError("provider timeout")

        with self.assertRaises(upload.ResumeVerificationError):
            self.run_extract(section=fails)

    def test_unsplittable_text_falls_back_to_the_single_call(self):
        fallback = ResumeProfile(name="Alex Example")
        with patch.object(upload, "classify_and_extract_resume", return_value=fallback) as single:
            profile, described = fast_upload.extract("One paragraph with no headings.")
        self.assertIs(profile, fallback)
        # The fallback stays on the light model, not the configured upload model.
        self.assertEqual(
            single.call_args.args, ("One paragraph with no headings.", fast_upload.SECTION_MODEL)
        )
        self.assertIn("sections not found", described)


if __name__ == "__main__":
    unittest.main()
