"""Characterize posting normalization, identity and Adzuna helpers in collection."""

import os
import sys
import unittest
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

from backend.search.ingestion import collection, ingestion_log


def _module_of(function):
    # Patch where the function lives, so these tests survive a module split.
    return sys.modules[function.__module__]


class PostingFieldTests(unittest.TestCase):
    def test_text_value_joins_lists_and_reads_nested_labels(self):
        item = {
            "skills": [{"label": "Python"}, {"name": "SQL"}, {"text": ""}, "Go", None],
            "place": {"location": "Sydney"},
            "empty": "",
        }
        self.assertEqual(collection._text_value(item, "skills"), "Python, SQL, Go")
        self.assertEqual(collection._text_value(item, "empty", "place"), "Sydney")
        self.assertEqual(collection._text_value(item, "missing", default="x"), "x")

    def test_parse_posted_at_handles_relative_and_naive_dates(self):
        now = datetime.now(timezone.utc)
        yesterday = collection._parse_posted_at("Yesterday")
        self.assertLess(abs((now - yesterday) - timedelta(days=1)), timedelta(seconds=5))
        weeks = collection._parse_posted_at("3 weeks ago")
        self.assertLess(abs((now - weeks) - timedelta(weeks=3)), timedelta(seconds=5))
        self.assertIsNone(collection._parse_posted_at("sometime"))
        self.assertEqual(
            collection._parse_posted_at("2026-01-02T03:04:05"),
            datetime(2026, 1, 2, 3, 4, 5, tzinfo=timezone.utc),
        )

    def test_age_filter_logs_drops_and_zero_days_keeps_everything(self):
        old = {"title": "Old", "posted_at": "2001-01-01"}
        new = {"title": "New", "posted_at": datetime.now(timezone.utc).isoformat()}
        jobs = [old, new]
        self.assertIs(collection._filter_recent_jobs(jobs, 0), jobs)
        log = ingestion_log.IngestionLog()
        with ingestion_log.recording(log):
            self.assertEqual(collection._filter_recent_jobs(jobs, 7), [new])
        self.assertEqual(
            [(row["title"], row["reason"]) for row in log.dropped],
            [("Old", "posted too long ago")],
        )

    def test_location_filter_removes_unmatched_postings(self):
        jobs = [{"location": "Sydney NSW"}, {"location": "Paris, France"}]
        self.assertEqual(
            collection._filter_requested_locations(jobs, ["Sydney"]),
            [{"location": "Sydney NSW"}],
        )


class PostingIdentityTests(unittest.TestCase):
    def test_canonical_url_variants(self):
        self.assertEqual(collection._canonical_url("No URL provided"), "")
        self.assertEqual(collection._canonical_url(" Example/Path/ "), "example/path")
        self.assertEqual(
            collection._canonical_url("HTTPS://Jobs.Test/a/?utm_x=1&id=2&trk=3"),
            "https://jobs.test/a?id=2",
        )
        self.assertEqual(collection._canonical_url("http://[bad/x/"), "http://[bad/x")

    def test_near_identical_descriptions_keep_the_longer_copy(self):
        text = "Build data pipelines in Python and SQL for analytics teams. " * 3
        short = dict(url="https://a.test/1", company="Co", title="Analyst",
                     location="Sydney", description=text)
        long = {**short, "url": "https://b.test/2", "description": text + "Extra."}
        self.assertEqual(collection.deduplicate_jobs([short, long]), [long])


class AdzunaTests(unittest.TestCase):
    def test_country_for_location(self):
        self.assertEqual(collection._country_for_location("Berlin, Germany"), "de")
        self.assertEqual(collection._country_for_location("London"), "gb")
        self.assertIsNone(collection._country_for_location("Atlantis", default=None))
        with patch.dict(os.environ, {"ADZUNA_COUNTRY": "NZ"}):
            self.assertEqual(collection._country_for_location("Atlantis"), "nz")

    def test_jobspy_countries_rejects_unsupported_fallback(self):
        with patch.dict(os.environ, {"ADZUNA_COUNTRY": "zz"}):
            with self.assertRaisesRegex(ValueError, "indeed does not support"):
                collection._jobspy_countries("Atlantis", "indeed")

    def test_adzuna_requires_credentials(self):
        with patch.dict(os.environ, {"ADZUNA_APP_ID": "", "ADZUNA_APP_KEY": ""}):
            with self.assertRaisesRegex(ValueError, "ADZUNA_APP_ID"):
                collection._fetch_adzuna_jobs(["Analyst"], ["Sydney"], 5, False, 0)

    def fetch(self, page, locations, **kwargs):
        module = _module_of(collection._fetch_adzuna_jobs)
        with patch.dict(os.environ, {"ADZUNA_APP_ID": "id", "ADZUNA_APP_KEY": "key"}), \
                patch.object(module, "_adzuna_page", side_effect=page) as mock:
            return collection._fetch_adzuna_jobs(["Analyst"], locations, 5, False, 0, **kwargs), mock

    def test_worldwide_searches_every_country_without_a_location(self):
        jobs, mock = self.fetch(lambda *a, **k: [], ["Worldwide"])
        self.assertEqual(jobs, [])
        calls = {(c.args[1], c.args[2], c.kwargs["label"]) for c in mock.call_args_list}
        self.assertEqual(
            calls, {("", code, name) for code, name in collection.ADZUNA_COUNTRIES.items()}
        )

    def test_failure_reports_through_on_error_or_raises(self):
        def page(*args, **kwargs):
            raise RuntimeError("down")

        errors = []
        jobs, _ = self.fetch(page, ["Sydney"], on_error=errors.append)
        self.assertEqual(jobs, [])
        self.assertEqual(len(errors), 1)
        with self.assertRaises(RuntimeError):
            self.fetch(page, ["Sydney"])

    def test_cancelled_search_skips_pages(self):
        jobs, mock = self.fetch(lambda *a, **k: [], ["Sydney"], should_cancel=lambda: True)
        self.assertEqual(jobs, [])
        mock.assert_not_called()


if __name__ == "__main__":
    unittest.main()
