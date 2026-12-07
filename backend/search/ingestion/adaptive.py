"""Bounded staged collection; yield is coverage, never a prediction of job fit."""

from backend.observability import stage, collection_batch, collection_step, mark
from backend.search.ingestion import ingestion_log
from contextvars import copy_context
from dataclasses import dataclass
import math
import os
import queue
import threading
import time

# Set by a hydrate step on a card whose description fetch was rate-limited or failed.
RETRY_FLAG = "description_retry"
# Seconds to wait before each end-of-search retry of those descriptions.
RETRY_WAITS = (30, 60, 120)


def _setting(name, default, maximum):
    """A whole-number setting from the environment, kept between 1 and `maximum`."""
    try:
        return min(maximum, max(1, int(os.getenv(name, str(default)))))
    except ValueError:
        return default


def settings():
    """Collection limits: search pages (batches), description reads (details), seconds."""
    return {
        "batches": _setting("JOB_COLLECTION_MAX_BATCHES", 30, 100),
        "details": _setting("JOB_COLLECTION_MAX_DETAILS", 60, 500),
        # Hard cap on the whole collection, description reads and retries included.
        "seconds": _setting("JOB_COLLECTION_MAX_SECONDS", 300, 3600),
    }


@dataclass
class Stream:
    """One board + role + location search, paged through over several rounds."""

    board: str
    query: str
    location: str
    country: str = "usa"
    offset: int = 0  # Where the next page starts.
    calls: int = 0  # Pages requested so far.
    raw: int = 0  # Cards received so far.
    useful: int = 0  # Postings it added to the results.
    active: bool = True  # False once it runs dry, fails or turns off-topic.
    last_page: tuple = ()  # The previous page, to notice a board repeating itself.
    # First page's share of titles holding every searched word; None until read.
    first_share: float | None = None

    @property
    def size(self):
        # Align offset-based boards to their native search-page boundaries.
        # Adzuna's largest page (50) gets the most jobs per limited free-tier call.
        return {
            "linkedin": 10,
            "seek": 20,
            "google": 10,
            "adzuna": 50,
        }.get(self.board, 20)


class Budget:
    """Counts pages and description reads against the limits, and tracks the deadline."""

    def __init__(self, config, cancelled=None, clock=time.monotonic):
        self.config = config
        self.cancelled = cancelled or (lambda: False)
        self.clock = clock
        # No "seconds" in the config means no time limit.
        seconds = config.get("seconds")
        self.deadline = clock() + seconds if seconds else None
        self.batches = self.details = 0
        # Set once search rounds end: descriptions of collected cards are then read
        # without the fetch limit; only cancellation stops them.
        self.finishing = False
        # Set for the end-of-search retry: boards that rate-limited may be asked again.
        self.retrying = False

    def timed_out(self):
        """Whether the time limit has passed."""
        return self.deadline is not None and self.clock() >= self.deadline

    def stopped(self):
        """Whether to stop now: cancelled by the user or out of time."""
        return self.cancelled() or self.timed_out()

    def can_detail(self):
        """Whether another description may be read now."""
        return not self.stopped() and (
            self.finishing or self.details < self.config["details"]
        )

    def fetch_detail(self, operation, job):
        # The collector is sequential; each admitted fetch consumes one slot.
        self.details += 1
        return operation(job)


def _on_role_share(rows, query):
    """Share of card titles that contain every word of the searched role."""
    from backend.search.ingestion.boards.linkedin_details import _tokens

    role = _tokens(query)
    if not rows or not role:
        return 0.0
    return sum(role <= _tokens(row.get("title", "")) for row in rows) / len(rows)


@stage("jobs.select_descriptions")
def select_details(jobs, queries, limit):
    """Reserve a quarter for board-order exploration outside title-ranked picks."""
    from backend.search.ingestion.boards.jobspy_details import screen_by_title

    if len(jobs) <= limit:
        return list(jobs)
    # Three quarters: the best title matches. One quarter: the next jobs in the board's
    # own order, in case a good job has an unusual title.
    explore = max(1, math.ceil(limit / 4))
    ranked = screen_by_title(jobs, queries, limit - explore)
    identities = {id(job) for job in ranked}
    return ranked + [job for job in jobs if id(job) not in identities][:explore]


@stage("jobs.adaptive_collection")
def collect(
    streams,
    fetch_cards,
    hydrate,
    early,
    final,
    unique,
    config,
    *,
    on_status=None,
    on_progress=None,
    on_error=None,
    cancelled=None,
    sleep=time.sleep,
    clock=time.monotonic,
    background=(),
    duplicate=None,
):
    """`background` boards read descriptions in their own thread while the rounds go on.

    Before any description fetch, `duplicate(job, others)` may name a kept posting from
    another board that is the same job; the card is then dropped instead of fetched.

    How it works: each round fetches one page of job cards from one stream, filters
    them, and reads descriptions for the most promising few. After the rounds, the
    remaining cards' descriptions are read, then failed reads are retried. Callers
    pass in the board-specific steps: fetch_cards, hydrate (read descriptions),
    early/final (filters before/after the description) and unique (deduplicate).
    """
    budget = Budget(config, cancelled, clock)
    # Background reads are not held to the round fetch limit; cancellation or the time
    # limit stops them, sharing the main deadline.
    side = Budget(config, cancelled, clock)
    side.deadline = budget.deadline
    side.finishing = True
    # Guards the lists below, which background threads also change.
    lock = threading.Lock()
    # Per-board queues and threads for background reads, and errors they raised.
    inboxes, workers, failures = {}, [], []
    # results: kept postings. seen: every card so far, for deduplication.
    # pending: cards waiting for a description read. retry: reads to try again.
    results, seen, pending, retry = [], [], [], []
    # First occurrence of every board/role pair comes before additional locations.
    occurrences = {}
    ordered = []
    for index, stream in enumerate(streams):
        key = (stream.board, stream.query)
        occurrence = occurrences.get(key, 0)
        occurrences[key] = occurrence + 1
        ordered.append((occurrence, index, stream))
    unvisited = [row[2] for row in sorted(ordered, key=lambda row: row[:2])]
    # How many descriptions each stream's first page may read: the read limit shared
    # evenly across the board/role pairs, so early streams can't use it all.
    initial_slice = max(
        1, config["details"] // max(1, min(len(occurrences), config["batches"]))
    )

    def status(text):
        """Show a progress message, unless the search was cancelled."""
        if on_status and not budget.cancelled():
            on_status(text)

    def enrich(rows, budget=budget):
        """Read descriptions, keep eligible jobs; return how many joined the results."""
        nonlocal results
        rows = not_elsewhere(rows)
        if not rows:
            return 0
        # Out of time or cancelled: park the cards; they are reported as not read.
        if budget.stopped():
            with lock:
                pending.extend(rows)
            return 0
        hydrated = hydrate(rows, budget)
        # Sort each card: retry later, drop, wait for the checkpoint, or keep.
        with lock:
            before = len(results)
            with collection_step("filter_descriptions") as trace:
                accepted = []
                for job in hydrated:
                    if job.pop(RETRY_FLAG, False) and not job.get("description"):
                        # Rate-limited or failed, not empty: try again before the search ends.
                        retry.append(job)
                    elif not job.get("description"):
                        if budget.can_detail():
                            ingestion_log.drop(job, "description", "no usable description")
                        else:
                            # Skipped for a round limit; read it at the checkpoint.
                            pending.append(job)
                    elif final(job):
                        accepted.append(job)
                if trace is not None:
                    trace["result_count"] = len(accepted)
            # Add the kept jobs to the results, removing any duplicates.
            with collection_step("merge_unique_results") as trace:
                results = unique(results + accepted, [])
                if trace is not None:
                    trace["result_count"] = len(results)
            added = len(results) - before
            if on_progress:
                on_progress(len(results))
        return added

    def not_elsewhere(rows):
        # Skip a card's description fetch, on any board, when another board already gave
        # this job. Cards that arrived with text are left to the merge, which keeps the
        # longer description.
        if duplicate is None:
            return rows
        with lock:
            kept_jobs = list(results)
        kept = []
        for job in rows:
            board = job.get("source_platform")
            match = None if job.get("description") else duplicate(
                job, [other for other in kept_jobs if other.get("source_platform") != board]
            )
            if match is None:
                kept.append(job)
            else:
                ingestion_log.drop(
                    job,
                    "deduplicate",
                    "duplicate posting",
                    duplicate_of=ingestion_log.matched(
                        match, "same company, title and city on another board; not fetched"
                    ),
                )
        return kept

    def read_in_background(inbox):
        """Thread body: read descriptions for each batch queued for this board, until None."""
        try:
            while (item := inbox.get()) is not None:
                stream, rows = item
                if not budget.cancelled():
                    stream.useful += enrich(rows, side)
        except BaseException as exc:  # Re-raised by the collector after the join.
            failures.append(exc)

    def queue_background(stream, rows):
        """Hand cards to the board's background thread, starting it on first use."""
        if stream.board not in inboxes:
            inboxes[stream.board] = queue.Queue()
            worker = threading.Thread(
                target=copy_context().run,
                args=(read_in_background, inboxes[stream.board]),
                name=f"descriptions-{stream.board}",
                daemon=True,
            )
            workers.append(worker)
            worker.start()
        inboxes[stream.board].put((stream, rows))

    def _rounds():
        nonlocal pending, retry
        # Search until every batch is used (or every stream runs dry); waiting cards are
        # read at the checkpoint below.
        while budget.batches < config["batches"] and not budget.stopped():
            # Pick the next stream: first visit every stream once, then favour the
            # streams whose cards most often became results (fewer pages breaks ties).
            if unvisited:
                stream = unvisited.pop(0)
            else:
                available = [stream for stream in streams if stream.active]
                if not available:
                    break
                stream = max(
                    available,
                    key=lambda item: ((item.useful + 1) / (item.raw + 2), -item.calls),
                )
            if not stream.active:
                continue
            with collection_batch(
                stream.board, budget.batches + 1, stream.offset
            ) as batch_trace:
                status(
                    f"Collection round {budget.batches + 1}/{config['batches']}: {stream.board} — collecting another batch."
                )
                budget.batches += 1
                stream.calls += 1
                # Fetch one page of cards. A failing board is switched off and reported;
                # other boards carry on.
                try:
                    rows = fetch_cards(stream, budget)
                except Exception:
                    mark("partial")
                    stream.active = False
                    if on_error:
                        on_error(
                            f"{stream.board}: collection failed. Other sources can continue; results may be incomplete."
                        )
                    else:
                        raise
                    continue
                # The same page as last time means the board has no more pages.
                signature = tuple(
                    job.get("url")
                    or (
                        job.get("title", ""),
                        job.get("company", ""),
                        job.get("location", ""),
                    )
                    for job in rows
                )
                if signature and signature == stream.last_page:
                    stream.active = False
                    continue
                stream.last_page = signature
                raw_count = len(rows)
                ingestion_log.collected(stream.board, raw_count)
                stream.raw += raw_count
                stream.offset += stream.size
                # A short page is the last page.
                if raw_count < stream.size:
                    stream.active = False
                # Boards rank by relevance, so a page far less on-role than the first is
                # their loose tail: keep it, then stop paging (1/4 measured on SEEK).
                share = _on_role_share(rows, stream.query)
                if stream.first_share is None:
                    stream.first_share = share
                elif share < stream.first_share / 4:
                    stream.active = False
                # Filter the cards on what they show (title, location…), then drop any
                # already seen in this search or earlier ones.
                with collection_step("filter_cards") as trace:
                    eligible = [job for job in rows if early(job)]
                    if trace is not None:
                        trace["result_count"] = len(eligible)
                with collection_step("deduplicate_incoming") as trace:
                    fresh = unique(eligible, seen)
                    if trace is not None:
                        trace["result_count"] = len(fresh)
                seen.extend(fresh)
                # Stop fully filtered pages; history-only duplicates can advance to new pages.
                if rows and not eligible:
                    stream.active = False
                if stream.board in background:
                    # Read at the board's own pace while the rounds go on.
                    queue_background(stream, fresh)
                    continue
                # Read descriptions for up to 10 of the best cards now (fewer on a
                # stream's first page); the rest wait for the checkpoint.
                selected = select_details(
                    fresh,
                    [stream.query],
                    min(10, initial_slice if stream.calls == 1 else 10),
                )
                selected_ids = {id(job) for job in selected}
                pending.extend(job for job in fresh if id(job) not in selected_ids)
                added = enrich(selected)
                stream.useful += added
                if batch_trace is not None:
                    batch_trace["result_count"] = added
        # Checkpoint: card collection is over; read every remaining description.
        budget.finishing = True
        if pending and not budget.cancelled():
            status(
                f"Job search finished; reading descriptions for {len(pending)} collected postings…"
            )
        # Read the waiting cards 10 at a time, best title matches first.
        deferred_round = 1
        while pending and not budget.stopped():
            with collection_batch("mixed", deferred_round, deferred=True) as batch_trace:
                selected = select_details(pending, [stream.query for stream in streams], 10)
                chosen = {id(job) for job in selected}
                pending = [job for job in pending if id(job) not in chosen]
                added = enrich(selected)
                if batch_trace is not None:
                    batch_trace["result_count"] = added
            deferred_round += 1
        # Background reads finish before the retries, which ask each board once more.
        # None tells each background thread it has no more work.
        for inbox in inboxes.values():
            inbox.put(None)
        if any(worker.is_alive() for worker in workers) and not budget.cancelled():
            status(
                "Job search finished; waiting for "
                + ", ".join(sorted(inboxes))
                + " descriptions still being read…"
            )
        for worker in workers:
            worker.join()
        # An error inside a background thread is raised here, in the main flow.
        if failures:
            raise failures[0]
        # Descriptions a board rate-limited or failed: wait, then read them before ending.
        budget.retrying = True
        for wait in RETRY_WAITS:
            if not retry or budget.stopped():
                break
            status(
                f"Waiting {wait} s, then retrying {len(retry)} descriptions that were rate-limited or failed…"
            )
            # Wait one second at a time so a cancel or the time limit stops the wait.
            for _ in range(wait):
                if budget.stopped():
                    break
                sleep(1)
            if budget.stopped():
                break
            rows, retry = retry, []
            enrich(rows)
        if budget.cancelled():
            return []
        # Record in the drop report every card whose description was never read.
        for job in retry:
            ingestion_log.drop(
                job, "description", "rate-limited or failed; not read after retries"
            )
        # Cards whose description was never read before the time limit.
        for job in pending:
            ingestion_log.drop(job, "budget", "time limit reached; description not read")
        # Summarise why collection ended and how much of the search it covered.
        coverage = sum(stream.calls > 0 for stream in streams)
        # Searching ends when the time limit passes, the batches are used, or every stream runs dry.
        if budget.timed_out():
            reason = f"time limit ({config['seconds']} s) reached"
        elif budget.batches >= config["batches"]:
            reason = "batch limit reached"
        else:
            reason = "collection finished"
        status(
            f"Adaptive {reason}: {len(results)} eligible postings; {budget.batches}/{config['batches']} search batches, {budget.details + side.details} new description fetches; {coverage}/{len(streams)} search combinations visited. Find more jobs can expand the pool."
        )
        return results

    try:
        return _rounds()
    finally:
        # Stop idle workers on every exit, including a raised card error.
        for inbox in inboxes.values():
            inbox.put(None)

