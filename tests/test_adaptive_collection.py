"""Bounded collection behavior using synthetic postings and no external calls."""

import os
import tempfile
import unittest
from unittest.mock import patch

import pandas as pd
from backend.search.ingestion import adaptive
from backend.search.ingestion.boards import jobspy_details
from backend.search.ingestion.collection import fetch_job_vacancies


def posting(i, **extra):
    return dict(
        title=f"Engineer {i}",
        company=f"Company {i}",
        url=f"https://example.test/jobs/{i}",
        location="Sydney, Australia",
        description="Engineering work",
        source_platform="indeed",
        **extra,
    )


def unique(rows, previous):
    seen = {r["url"] for r in previous}
    result = []
    for row in rows:
        if row["url"] not in seen:
            result.append(row)
            seen.add(row["url"])
    return result


class AdaptiveTests(unittest.TestCase):
    def run_collection(self, streams, cards, **kwargs):
        config = dict(batches=4, details=20)
        config.update(kwargs.pop("config", {}))
        return adaptive.collect(
            streams,
            cards,
            kwargs.pop("hydrate", lambda rows, budget: rows),
            kwargs.pop("early", lambda row: True),
            lambda row: True,
            kwargs.pop("unique", unique),
            config,
            **kwargs,
        )

    def test_visits_boards_before_expanding_best_yield(self):
        calls = []

        def cards(stream, budget):
            calls.append((stream.board, stream.offset))
            rows = [
                posting(f"{stream.board}-{stream.offset+i}") for i in range(stream.size)
            ]
            return (
                rows
                if stream.board == "indeed"
                else [dict(r, description="") for r in rows]
            )

        self.run_collection(
            [adaptive.Stream(b, "Engineer", "Sydney") for b in ["linkedin", "indeed"]],
            cards,
        )
        self.assertEqual(
            calls, [("linkedin", 0), ("indeed", 0), ("indeed", 20), ("indeed", 40)]
        )

    def test_exploration_includes_a_non_title_match(self):
        rows = [
            dict(posting(i), title="Engineer" if i else "Unusual role")
            for i in range(20)
        ]
        selected = adaptive.select_details(rows, ["Engineer"], 4)
        self.assertEqual(len(selected), 4)
        self.assertIn(rows[0], selected)

    def test_filters_before_details_and_keeps_every_read_job(self):
        admitted = []

        def hydrate(rows, budget):
            admitted.extend(rows)
            return rows

        result = self.run_collection(
            [adaptive.Stream("indeed", "Engineer", "Sydney")],
            lambda *_: [posting(i) for i in range(20)],
            hydrate=hydrate,
            early=lambda row: int(row["url"].split("/")[-1]) % 2 == 0,
        )
        # No candidate cap: all 10 eligible postings on the page are read and kept.
        self.assertEqual(len(result), 10)
        self.assertTrue(
            all(int(row["url"].split("/")[-1]) % 2 == 0 for row in admitted)
        )

    def test_known_page_does_not_prevent_find_more(self):
        old = [posting(i) for i in range(20)]
        calls = []

        def cards(stream, budget):
            calls.append(stream.offset)
            return old if not stream.offset else [posting(21)]

        result = self.run_collection(
            [adaptive.Stream("indeed", "Engineer", "Sydney")],
            cards,
            unique=lambda rows, previous: unique(rows, old + previous),
        )
        self.assertEqual(calls, [0, 20])
        self.assertEqual([r["url"] for r in result], [posting(21)["url"]])

    def test_repeated_page_stops_and_deduplicates(self):
        calls = []

        def cards(*_):
            calls.append(1)
            return [posting(i) for i in range(20)]

        result = self.run_collection(
            [adaptive.Stream("indeed", "Engineer", "Sydney")], cards
        )
        self.assertEqual(len(calls), 2)
        self.assertEqual(len(result), 20)

    def test_paging_stops_at_the_boards_off_role_tail(self):
        # Share of titles holding every searched word, page by page (board relevance order).
        shares = [1.0, 0.4, 0.2, 1.0]
        calls = []

        def cards(stream, budget):
            page = stream.offset // 20
            calls.append(page)
            on_role = int(shares[page] * 20)
            return [
                dict(
                    posting(f"{page}-{i}"),
                    title="AI Engineer" if i < on_role else "Data Engineer",
                )
                for i in range(20)
            ]

        result = self.run_collection(
            [adaptive.Stream("indeed", "AI Engineer", "Sydney")], cards
        )
        # Page 3 (0.2) is under a quarter of page 1 (1.0): it is kept, then paging stops.
        self.assertEqual(calls, [0, 1, 2])
        self.assertEqual(len(result), 60)

    def test_every_batch_is_used_and_cancellation_stops_it(self):
        calls = []

        def cards(stream, budget):
            calls.append(stream.offset)
            # Cards without text wait for a fetch; many waiting must not end the search.
            return [dict(posting(f"{stream.offset}-{i}"), description="") for i in range(20)]

        def hydrate(rows, budget):
            return [dict(row, description="Fetched") for row in rows]

        result = self.run_collection(
            [adaptive.Stream("indeed", "Engineer", "Sydney")],
            cards,
            hydrate=hydrate,
            config=dict(batches=4, details=5),
        )
        # No time limit and no early stop: all 4 batches run, then every card is read.
        self.assertEqual(calls, [0, 20, 40, 60])
        self.assertEqual(len(result), 80)
        result = self.run_collection(
            [adaptive.Stream("indeed", "Engineer", "Sydney")],
            lambda *_: self.fail("cancelled search fetched"),
            cancelled=lambda: True,
        )
        self.assertEqual(result, [])

    def test_time_limit_stops_searching_and_drops_unread_cards(self):
        from backend.search.ingestion import ingestion_log

        now, calls, log = [0], [], ingestion_log.IngestionLog()

        def cards(stream, budget):
            calls.append(stream.offset)
            now[0] += 100  # Each batch takes 100 s.
            return [dict(posting(f"{stream.offset}-{i}"), description="") for i in range(20)]

        def hydrate(rows, budget):
            return [dict(row, description="Fetched") for row in rows]

        with ingestion_log.recording(log):
            result = self.run_collection(
                [adaptive.Stream("indeed", "Engineer", "Sydney")],
                cards,
                hydrate=hydrate,
                clock=lambda: now[0],
                config=dict(batches=10, details=5, seconds=250),
            )
        # Batches start at 0, 100 and 200 s; the third returns at 300 s, past the limit,
        # so its cards and every waiting card are dropped instead of read.
        self.assertEqual(calls, [0, 20, 40])
        self.assertEqual(len(result), 5 + 10)
        reasons = {(job["stage"], job["reason"]) for job in log.dropped}
        self.assertEqual(reasons, {("budget", "time limit reached; description not read")})
        self.assertEqual(sum(log.counts.values()), 15 + 10 + 20)

    def test_time_limit_cuts_retry_waits_short(self):
        now = [0]

        def hydrate(rows, budget):
            for row in rows:
                row[adaptive.RETRY_FLAG] = True
            return rows

        def sleep(seconds):
            now[0] += seconds

        result = self.run_collection(
            [adaptive.Stream("indeed", "Engineer", "Sydney")],
            lambda stream, budget: [dict(posting(1), description="")] if stream.offset == 0 else [],
            hydrate=hydrate,
            clock=lambda: now[0],
            sleep=sleep,
            config=dict(seconds=45),
        )
        self.assertEqual(result, [])
        # Stopped inside the second wait instead of waiting 30 + 60 + 120 s.
        self.assertEqual(now[0], 45)

    def test_default_time_limit_is_300_seconds(self):
        with patch.dict(os.environ):
            os.environ.pop("JOB_COLLECTION_MAX_SECONDS", None)
            self.assertEqual(adaptive.settings()["seconds"], 300)

    def test_fetch_limit_defers_descriptions_to_the_checkpoint(self):
        def hydrate(rows, budget):
            for row in rows:
                if budget.can_detail():
                    budget.fetch_detail(lambda job: None, row)
                    row["description"] = "Fetched"
            return rows

        result = self.run_collection(
            [adaptive.Stream("indeed", "Engineer", "Sydney")],
            lambda stream, budget: [
                dict(posting(f"{stream.offset}-{i}"), description="") for i in range(3)
            ]
            if stream.offset == 0
            else [],
            hydrate=hydrate,
            config=dict(details=1),
        )
        self.assertEqual(len(result), 3)
        self.assertTrue(all(job["description"] == "Fetched" for job in result))

    def test_waiting_cards_do_not_end_the_search_early(self):
        calls = []

        def cards(stream, budget):
            calls.append((stream.query, stream.offset))
            return [
                dict(posting(f"{stream.query}-{stream.offset}-{i}"), description="")
                for i in range(stream.size)
            ]

        def hydrate(rows, budget):
            for row in rows:
                if budget.can_detail():
                    budget.fetch_detail(lambda job: None, row)
                    row["description"] = "Fetched"
            return rows

        result = self.run_collection(
            [
                adaptive.Stream("indeed", "Engineer", "Sydney"),
                adaptive.Stream("indeed", "Analyst", "Sydney"),
            ],
            cards,
            hydrate=hydrate,
            config=dict(details=5),
        )
        # The first page fills the 5-fetch budget, yet all 4 batches still run; the
        # checkpoint then reads every collected card.
        self.assertEqual(
            calls, [("Engineer", 0), ("Analyst", 0), ("Engineer", 20), ("Analyst", 20)]
        )
        self.assertEqual(len(result), 80)

    def test_description_budget_still_allows_cache(self):
        with tempfile.TemporaryDirectory() as directory:
            cache = jobspy_details.DescriptionCache(directory)
            cache.put(
                "seek:" + posting(2)["url"], {"description": "Cached description"}
            )
            budget = adaptive.Budget(dict(details=1))
            fetched = []

            def fetch(row):
                fetched.append(row)
                return {"description": "Fetched description"}

            rows = [dict(posting(i), description="") for i in range(3)]
            jobspy_details.hydrate(
                "seek",
                rows,
                cache=cache,
                fetch=lambda row: budget.fetch_detail(fetch, row),
                can_fetch=budget.can_detail,
            )
            self.assertEqual(len(fetched), 1)
            self.assertEqual(rows[2]["description"], "Cached description")
            self.assertFalse(rows[1]["description"])

    def test_web_mode_filters_cards_before_seek_details(self):
        with tempfile.TemporaryDirectory() as directory, patch.dict(
            "os.environ",
            {
                "JOB_SEARCH_PROVIDER": "jobspy",
                "JOB_COLLECTION_CACHE_TTL_SECONDS": "0",
                "JOBSPY_DESCRIPTION_CACHE_DIR": directory,
                "JOB_COLLECTION_MAX_BATCHES": "2",
            },
        ), patch.dict("backend.search.ingestion.board_cooldown._UNTIL", {}, clear=True), patch(
            "backend.search.ingestion.boards.seek.collect",
            return_value=[
                dict(posting(1), source_platform="seek", description=""),
                dict(
                    posting(2),
                    source_platform="seek",
                    location="London, UK",
                    description="",
                ),
            ],
        ) as cards, patch(
            "backend.search.ingestion.boards.seek._request", return_value="html"
        ) as fetch, patch(
            "backend.search.ingestion.boards.seek.description", return_value="Engineering work"
        ):
            rows = fetch_job_vacancies(
                ["Engineer"], ["Sydney"], ["seek"], adaptive=True, posted_days_old=0
            )
            self.assertEqual(len(rows), 1)
            self.assertEqual(fetch.call_count, 1)
            self.assertFalse(cards.call_args.kwargs["fetch_description"])
            self.assertEqual(cards.call_args.kwargs["page_limit"], 1)

    def test_jobspy_offsets_and_combined_batch_budget(self):
        calls = []

        def scrape(**kwargs):
            calls.append(kwargs)
            offset = kwargs.get("offset", 0)
            return pd.DataFrame(
                [
                    dict(
                        title=f"Engineer {i}",
                        company=f"Company {i}",
                        job_url=f"https://example.test/{i}",
                        location="Sydney, Australia",
                        description="Engineering work",
                        site="indeed",
                    )
                    for i in range(offset, offset + 20)
                ]
            )

        with tempfile.TemporaryDirectory() as directory, patch.dict(
            "os.environ",
            {
                "JOB_SEARCH_PROVIDER": "jobspy",
                "JOB_COLLECTION_CACHE_TTL_SECONDS": "0",
                "JOBSPY_DESCRIPTION_CACHE_DIR": directory,
                "JOB_COLLECTION_MAX_BATCHES": "2",
            },
        ), patch.dict("backend.search.ingestion.board_cooldown._UNTIL", {}, clear=True), patch(
            "jobspy.scrape_jobs", side_effect=scrape
        ):
            rows = fetch_job_vacancies(
                ["Engineer"], ["Sydney"], ["indeed"], adaptive=True, posted_days_old=0
            )
        self.assertEqual([c.get("offset", 0) for c in calls], [0, 20])
        self.assertEqual(len(rows), 40)
        self.assertTrue(all(c["fetch_description"] for c in calls))

    @patch.object(adaptive, "RETRY_WAITS", (0, 0, 0))
    def test_seek_rate_limit_stops_subsequent_detail_requests(self):
        from backend.search.ingestion.boards.seek import SeekError

        errors = []
        with tempfile.TemporaryDirectory() as directory, patch.dict(
            "os.environ",
            {
                "JOB_SEARCH_PROVIDER": "jobspy",
                "JOB_COLLECTION_CACHE_TTL_SECONDS": "0",
                "JOBSPY_DESCRIPTION_CACHE_DIR": directory,
            },
        ), patch.dict("backend.search.ingestion.board_cooldown._UNTIL", {}, clear=True), patch(
            "backend.search.ingestion.boards.seek.collect",
            return_value=[
                dict(posting(i), source_platform="seek", description="")
                for i in range(3)
            ],
        ), patch(
            "backend.search.ingestion.boards.seek._request",
            side_effect=SeekError(
                "SEEK is temporarily rate-limited. Retry later.", rate_limited=True
            ),
        ) as fetch:
            rows = fetch_job_vacancies(
                ["Engineer"],
                ["Sydney"],
                ["seek"],
                adaptive=True,
                posted_days_old=0,
                on_error=errors.append,
            )
            self.assertEqual(rows, [])
            # A 429 stops the rest of each pass: one request at first, one per retry.
            self.assertEqual(fetch.call_count, 1 + len(adaptive.RETRY_WAITS))
            self.assertTrue(any("rate-limited" in error for error in errors))

    def test_any_board_skips_fetching_a_job_kept_from_another_board(self):
        from backend.search.ingestion.collection import card_duplicate

        indeed = dict(posting("indeed-1"), company="Acme Pty Ltd", title="Data Engineer")
        seek = [
            dict(
                posting(f"seek-{i}"),
                company=company,
                title="Data Engineer",
                source_platform="seek",
                description="",
            )
            for i, company in enumerate(["Acme", "Other Co"])
        ]
        fetched = []

        def hydrate(rows, budget):
            fetched.extend(row["company"] for row in rows if row["source_platform"] == "seek")
            return [dict(row, description=row["description"] or "Fetched") for row in rows]

        result = self.run_collection(
            [adaptive.Stream(board, "Engineer", "Sydney") for board in ["indeed", "seek"]],
            lambda stream, budget: [] if stream.offset else (
                [indeed] if stream.board == "indeed" else seek
            ),
            hydrate=hydrate,
            duplicate=card_duplicate,
        )
        self.assertEqual(fetched, ["Other Co"])
        self.assertEqual(sorted(job["company"] for job in result), ["Acme Pty Ltd", "Other Co"])

    def test_card_with_its_description_is_left_to_the_merge(self):
        checked = []

        def duplicate(job, others):
            checked.append(job["url"])
            return others[0] if others else None

        self.run_collection(
            [adaptive.Stream(board, "Engineer", "Sydney") for board in ["indeed", "seek"]],
            lambda stream, budget: [] if stream.offset else [
                dict(posting(stream.board), source_platform=stream.board)
            ],
            duplicate=duplicate,
        )
        # Both cards arrived with text; neither is dropped before the merge.
        self.assertEqual(checked, [])

    def test_failure_keeps_other_source_results(self):
        errors = []

        def cards(stream, budget):
            if stream.board == "linkedin":
                raise RuntimeError("synthetic source failure")
            return [posting(1)]

        rows = self.run_collection(
            [
                adaptive.Stream(board, "Engineer", "Sydney")
                for board in ["linkedin", "indeed"]
            ],
            cards,
            on_error=errors.append,
        )
        self.assertEqual(len(rows), 1)
        self.assertEqual(len(errors), 1)


class BackgroundDescriptionTests(unittest.TestCase):
    """A paced board reads its descriptions in a thread while the rounds continue."""

    def collect(self, streams, cards, hydrate, **kwargs):
        return adaptive.collect(
            streams,
            cards,
            hydrate,
            lambda row: True,
            lambda row: True,
            unique,
            dict(batches=4, details=20),
            background=("linkedin",),
            **kwargs,
        )

    def test_rounds_do_not_wait_for_background_reads(self):
        import threading

        calls, rounds_done = [], threading.Event()

        def cards(stream, budget):
            calls.append(stream.size)
            if len(calls) == 4:
                rounds_done.set()
            return [
                dict(
                    posting(f"{stream.board}-{stream.offset}-{i}"),
                    source_platform=stream.board,
                    description="",
                )
                for i in range(stream.size)
            ]

        def hydrate(rows, budget):
            if rows[0]["source_platform"] == "linkedin":
                # Times out (and fails the collection) if the rounds waited for this read.
                self.assertTrue(rounds_done.wait(5))
            return [dict(row, description="Fetched") for row in rows]

        result = self.collect(
            [adaptive.Stream(board, "Engineer", "Sydney") for board in ["linkedin", "indeed"]],
            cards,
            hydrate,
        )
        # Every card from all 4 batches is still read before the search ends.
        self.assertEqual(len(calls), 4)
        self.assertEqual(len(result), sum(calls))

    def test_card_already_found_on_another_board_is_not_fetched(self):
        from backend.search.ingestion import ingestion_log
        from backend.search.ingestion.collection import card_duplicate

        indeed = dict(
            posting("indeed-1"),
            company="Acme Pty Ltd",
            title="Data Engineer",
            location="Sydney NSW",
            description="Build data pipelines",
        )
        linkedin = [
            dict(
                posting(f"linkedin-{i}"),
                company=company,
                title="Data Engineer",
                location="Sydney, New South Wales, Australia",
                source_platform="linkedin",
                description="",
            )
            for i, company in enumerate(["Acme", "Other Co"])
        ]
        fetched, log = [], ingestion_log.IngestionLog()

        def hydrate(rows, budget):
            fetched.extend(row["company"] for row in rows if row["source_platform"] == "linkedin")
            return [dict(row, description=row["description"] or "Fetched") for row in rows]

        with ingestion_log.recording(log):
            result = self.collect(
                [adaptive.Stream(board, "Engineer", "Sydney") for board in ["indeed", "linkedin"]],
                lambda stream, budget: [] if stream.offset else (
                    [indeed] if stream.board == "indeed" else linkedin
                ),
                hydrate,
                duplicate=card_duplicate,
            )
        self.assertEqual(fetched, ["Other Co"])
        self.assertEqual(
            sorted(job["company"] for job in result), ["Acme Pty Ltd", "Other Co"]
        )
        self.assertEqual(
            [(job["stage"], job["company"], job["duplicate_of"]["board"]) for job in log.dropped],
            [("deduplicate", "Acme", "indeed")],
        )


class DescriptionRetryTests(unittest.TestCase):
    """Rate-limited or failed descriptions are retried before the search ends."""

    def collect(self, hydrate):
        from backend.search.ingestion import ingestion_log

        waited, log = [], ingestion_log.IngestionLog()
        cards = lambda stream, budget: (
            [dict(posting(i), description="") for i in range(2)] if stream.offset == 0 else []
        )
        with ingestion_log.recording(log):
            rows = adaptive.collect(
                [adaptive.Stream("linkedin", "Engineer", "Sydney")],
                cards,
                hydrate,
                lambda row: True,
                lambda row: True,
                unique,
                dict(batches=4, details=20),
                sleep=waited.append,
            )
        reasons = [(job["stage"], job["reason"]) for job in log.dropped]
        return rows, len(waited), reasons

    def test_rate_limited_description_is_read_on_retry(self):
        calls = []

        def hydrate(rows, budget):
            calls.append(budget.retrying)
            for row in rows:
                if budget.retrying:
                    row["description"] = "Fetched later"
                else:
                    row[adaptive.RETRY_FLAG] = True
            return rows

        rows, waited, reasons = self.collect(hydrate)
        self.assertEqual([row["description"] for row in rows], ["Fetched later"] * 2)
        self.assertEqual(waited, adaptive.RETRY_WAITS[0])
        self.assertEqual(reasons, [])
        self.assertNotIn(adaptive.RETRY_FLAG, rows[0])

    def test_still_unread_after_every_retry_is_dropped_with_the_real_reason(self):
        def hydrate(rows, budget):
            for row in rows:
                row[adaptive.RETRY_FLAG] = True
            return rows

        rows, waited, reasons = self.collect(hydrate)
        self.assertEqual(rows, [])
        self.assertEqual(waited, sum(adaptive.RETRY_WAITS))
        self.assertEqual(
            reasons, [("description", "rate-limited or failed; not read after retries")] * 2
        )

    def test_page_without_description_is_dropped_without_waiting(self):
        rows, waited, reasons = self.collect(lambda rows, budget: rows)
        self.assertEqual((rows, waited), ([], 0))
        self.assertEqual(reasons, [("description", "no usable description")] * 2)


class RetryFlagTests(unittest.TestCase):
    def hydrate(self, fetch):
        jobs = [dict(posting(i), description="", source_platform="seek") for i in range(3)]
        with tempfile.TemporaryDirectory() as directory, patch.dict(
            "os.environ", {"JOBSPY_DESCRIPTION_CACHE_DIR": directory}
        ):
            jobspy_details.hydrate("seek", jobs, fetch=fetch, on_error=lambda message: None)
        return [bool(job.get(adaptive.RETRY_FLAG)) for job in jobs]

    def test_rate_limit_flags_the_failed_and_skipped_jobs(self):
        from backend.search.ingestion.boards.linkedin_details import RateLimited

        def fetch(job):
            raise RateLimited()

        self.assertEqual(self.hydrate(fetch), [True, True, True])

    def test_failed_request_is_flagged_but_an_empty_page_is_not(self):
        def fetch(job):
            if job["url"].endswith("/0"):
                raise OSError("timeout")
            return {}

        self.assertEqual(self.hydrate(fetch), [True, False, False])
