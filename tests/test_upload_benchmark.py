"""Upload benchmark scoring and summary; synthetic profiles, no model calls."""

import unittest

from backend.evaluation import upload_benchmark as bench
from backend.schemas.resume import ResumeProfile

TEXT = "Data Analyst Example Co 2024 Python SQL Bachelor Example University"


def profile(**fields):
    base = dict(
        name="Alex", work_history=["Data Analyst | Example Co | 2024 – Present |"],
        education=["Bachelor | Example University | 2020 – 2023 |"],
        tech_skills=["Python", "SQL"], years_of_experience=1.0, career_level="entry",
        preferred_domains=["Data Analyst"], source_text=TEXT,
    )
    return ResumeProfile(**{**base, **fields})


class ScoreTests(unittest.TestCase):
    def test_labels_are_scored_and_only_labelled_keys_appear(self):
        label = dict(years_of_experience=1.5, career_level="junior", tech_skills=["python", "Excel"], work_entries=None)
        result = bench.score(profile(), label)
        self.assertEqual(result["years_error"], 0.5)
        self.assertEqual(result["level_correct"], 0.0)
        self.assertEqual((result["skill_recall"], result["skill_precision"]), (0.5, 0.5))
        self.assertNotIn("work_entries_error", result)
        self.assertNotIn("agrees_level", result)

    def test_null_years_is_a_miss_not_zero_error(self):
        result = bench.score(profile(years_of_experience=None), dict(years_of_experience=2))
        self.assertIsNone(result["years_error"])
        self.assertEqual(result["years_null"], 1.0)


class SummaryTests(unittest.TestCase):
    def test_latency_and_means_use_successful_runs_and_count_fallbacks(self):
        def run(ok, seconds, note, **metrics):
            return dict(config="fast:m", ok=ok, note=note, latency=dict(total_seconds=seconds), metrics=metrics)

        row = bench.summarize([
            run(True, 2.0, "fast pipeline", years_error=1.0),
            run(True, 4.0, "current pipeline (x): sections not found", years_error=0.0),
            run(False, 1.0, "failed: RuntimeError"),
        ])[0]
        self.assertEqual((row["success_rate"], row["fell_back"]), (0.667, 1))
        self.assertEqual((row["median_seconds"], row["max_seconds"]), (3.0, 4.0))
        self.assertEqual(row["metrics"], {"years_error": 0.5})


if __name__ == "__main__":
    unittest.main()
