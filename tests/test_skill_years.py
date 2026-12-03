"""Per-skill years: posting extraction, resume years per skill, and the two Playground rules."""

import unittest
from datetime import date

from backend.search.matching.skill_years import (
    candidate_skill_years,
    posting_skill_years,
    skill_adjustment,
    skill_matches,
    skill_penalty,
    years_sentences,
)


class PostingSkillYearsTests(unittest.TestCase):
    def test_any_field_and_list_phrasing(self):
        self.assertEqual(posting_skill_years("Need 5+ years of experience in aged care."), {"aged care": 5})
        self.assertEqual(
            posting_skill_years("3 years' experience with React and Node.js is essential."),
            {"react": 3, "node js": 3},
        )
        self.assertEqual(posting_skill_years("• Forklift operation: 2+ years"), {"forklift operation": 2})
        self.assertEqual(posting_skill_years("At least 4 years of Python, SQL"), {"python": 4, "sql": 4})
        self.assertEqual(posting_skill_years("5 years of retail sales experience."), {"retail sales": 5})
        self.assertEqual(posting_skill_years("2 years in a fast-paced environment"), {})

    def test_overall_years_and_generic_phrases_are_not_skills(self):
        for text in ("5+ years of experience.", "5 years in a similar role", "3 years in the industry",
                     "Founded 10 years ago", "A company with 15 years of history", ""):
            self.assertEqual(posting_skill_years(text), {}, text)

    def test_repeated_skill_keeps_the_largest_and_caps_at_20(self):
        self.assertEqual(
            posting_skill_years("2 years of Excel. Ideally 4 years of Excel. 30 years of Welding."),
            {"excel": 4},
        )


def profile(**fields):
    return dict(dict(entry_evidence=[], tech_skills=[], soft_skills=[]), **fields)


def entry(kind, start, end, *skills):
    return dict(type=kind, start=start, end=end, hard_skills=list(skills), soft_skills=[])


class CandidateSkillYearsTests(unittest.TestCase):
    today = date(2026, 11, 1)

    def test_overlap_counts_once_and_present_runs_to_today(self):
        years = candidate_skill_years(profile(entry_evidence=[
            entry("job", "2024-01", "2024-12", "Python"),
            entry("project", "2024-07", "2025-06", "Python"),
            entry("internship", "2026-01", "present", "Customer Service"),
        ]), self.today)
        self.assertEqual(years["python"][0], "dated")
        self.assertAlmostEqual(years["python"][1], 1.5)
        self.assertAlmostEqual(years["customer service"][1], 11 / 12)

    def test_undated_education_and_listed_only(self):
        years = candidate_skill_years(profile(
            entry_evidence=[entry("education", "2020-01", "2023-12", "Statistics"),
                            entry("other", "", "", "First Aid")],
            tech_skills=["Excel"], soft_skills=["Teamwork"],
        ), self.today)
        self.assertEqual(years["statistics"], ("undated", None))
        self.assertEqual(years["first aid"], ("undated", None))
        self.assertEqual(years["excel"], ("listed", None))
        self.assertEqual(years["teamwork"], ("listed", None))

    def test_old_profile_without_evidence(self):
        self.assertEqual(candidate_skill_years({"tech_skills": None}), {})


class RuleTests(unittest.TestCase):
    def test_token_containment_matches_without_aliases(self):
        cand = {"react": ("dated", 2.0), "sql": ("listed", None)}
        self.assertEqual(skill_matches({"stakeholders": 2}, {"stakeholder management": ("dated", 2.0)})[0]["kind"], "dated")
        matches = skill_matches({"react js": 3, "sql server": 1, "welding": 2}, cand)
        self.assertEqual([(m["skill"], m["kind"], m["years"]) for m in matches],
                         [("react js", "dated", 2.0), ("sql server", "listed", None), ("welding", "none", None)])

    def test_adjustment_from_the_design_examples(self):
        def adj(cand):
            return skill_adjustment(skill_matches({"python": 4, "sql": 2}, cand))
        self.assertAlmostEqual(adj({"python": ("dated", 5.0), "sql": ("dated", 3.0)}), 0.1)
        self.assertAlmostEqual(adj({"python": ("dated", 3.0), "sql": ("dated", 1.0)}), 0.025)
        self.assertAlmostEqual(adj({"python": ("listed", None), "sql": ("undated", None)}), -0.065)
        self.assertAlmostEqual(adj({}), -0.1)
        # Dated evidence never scores below undated evidence.
        self.assertAlmostEqual(adj({"python": ("dated", 0.1), "sql": ("dated", 0.1)}), 0.2 * (0.25 - 0.5))
        self.assertEqual(skill_adjustment([]), 0.0)

    def test_penalty_is_the_worst_skill_with_a_one_year_stretch(self):
        matches = skill_matches({"python": 4, "sql": 2}, {"python": ("dated", 3.0), "sql": ("listed", None)})
        # Python gap 0 -> 1.0; SQL c=0.5, gap 0.5 -> 0.55.
        self.assertEqual(skill_penalty(matches), 0.55)
        self.assertEqual(skill_penalty(skill_matches({"welding": 6}, {})), 0.10)
        self.assertIsNone(skill_penalty([]))

    def test_years_sentences_show_phrases_the_skill_rule_misses(self):
        text = ("About us.\nTypically 5+ years delivering contact centre solutions with Genesys Cloud. "
                "Apply now.")
        self.assertEqual(posting_skill_years(text), {})
        self.assertEqual(years_sentences(text),
                         ["Typically 5+ years delivering contact centre solutions with Genesys Cloud."])


if __name__ == "__main__":
    unittest.main()
