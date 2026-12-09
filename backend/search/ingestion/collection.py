# Application entry point and helpers for collection.
from backend.observability import stage, submit, mark
from backend.search.matching.embedding_cache import CachedJobEmbeddings
from backend.search.ingestion.collection_cache import CollectionCache
from backend.search.ingestion import board_cooldown, ingestion_log
from backend import api_keys, models
from backend.paths import JOB_EMBEDDING_CACHE_DIR
from backend.search.matching.embedding_text import job_embedding_text
import os
import logging
import time
import re
from concurrent.futures import ThreadPoolExecutor, as_completed
from dotenv import load_dotenv
from urllib.error import HTTPError
import json

load_dotenv()


# Re-exported: callers and tests import these from collection.
from backend.search.ingestion.postings import (  # noqa: F401
    _text_value,
    _description_value,
    _posted_value,
    _parse_posted_at,
    _is_recent,
    _newest_first,
    _filter_recent_jobs,
    _worldwide,
    _location_matches,
    _filter_requested_locations,
    _canonical_url,
    _job_key,
    _COMPANY_SUFFIX,
    _board_identity,
    same_job_on_two_boards,
    card_duplicate,
    deduplicate_jobs,
)
from backend.search.ingestion.boards.adzuna import (  # noqa: F401
    ADZUNA_COUNTRIES,
    _adzuna_page,
    _country_for_location,
    _fetch_adzuna_jobs,
)


def _group_apify_locations(locations: list[str]) -> list[tuple[str, list[str]]]:
    """Combine hierarchical city inputs into one broad search per country."""
    if _worldwide(locations):
        return [("Worldwide", ["Worldwide"])]
    # Group by country: "Sydney, NSW, Australia" and "Perth, WA, Australia" become one
    # "Australia" search that remembers both requested places.
    groups = {}
    for location in locations:
        parts = [part.strip() for part in location.split(",") if part.strip()]
        # A full city/region/country value has a reliable country suffix. Keep
        # short or ambiguous values as independent searches for accuracy.
        country = parts[-1] if len(parts) >= 3 else location.strip()
        key = country.casefold()
        groups.setdefault(key, {"search_location": country, "locations": []})[
            "locations"
        ].append(location)
    return [(group["search_location"], group["locations"]) for group in groups.values()]


def _jobspy_countries(location: str, site: str) -> list[str]:
    """Select country indexes for boards that cannot search globally."""
    from jobspy.model import Country

    # Every country JobSpy knows, minus its combined pseudo-countries.
    supported = [
        country
        for country in Country
        if country.name not in {"WORLDWIDE", "US_CANADA"}
    ]
    # Worldwide: search every supported country.
    if _worldwide([location]):
        return [country.value[0].split(",")[0] for country in supported]
    # Otherwise the country named in the location, checking comma parts from the end.
    parts = [part.strip().casefold() for part in location.split(",")]
    for part in reversed(parts):
        for country in supported:
            aliases = country.value[0].split(",") + [country.value[1].split(":")[-1]]
            if part in aliases:
                return [country.value[0].split(",")[0]]
    # City-only inputs retain the existing country inference and AU fallback.
    code = _country_for_location(location)
    for country in supported:
        if code == country.value[1].split(":")[-1]:
            return [country.value[0].split(",")[0]]
    raise ValueError(f"{site} does not support the country for {location}.")


# How long to pause a board after it rate-limits us, and JobSpy's logger per board.
RATE_LIMIT_PAUSE_SECONDS = 30
_JOBSPY_LOGGERS = {"linkedin": "JobSpy:LinkedIn", "indeed": "JobSpy:Indeed"}


class _ScraperFailures(logging.Handler):
    """JobSpy sometimes logs an error and returns partial rows instead of raising."""

    def __init__(self):
        super().__init__(logging.ERROR)  # Only listen to error-level log lines.
        self.failed = False
        self.failures = set()  # (board, "429" / "403" / "unknown")

    def emit(self, record):
        """Called by logging for each JobSpy error line: note which board and status."""
        self.failed = True
        # Persist only an allowlisted source and status category, never raw logs
        # (which can contain request URLs, search terms or credentials).
        board = {
            "linkedin": "LinkedIn",
            "indeed": "Indeed",
        }.get(record.name.partition(":")[2].lower(), "A job board")
        message = record.getMessage()
        status = re.search(
            r"\b(?:status(?:\s+code)?|HTTP)\s*[:=]?\s*(429|403)\b", message, re.I
        )
        self.failures.add((board, status.group(1) if status else "unknown"))

    def messages(self):
        """One user-facing message per board and status seen."""
        messages = []
        for board, status in sorted(self.failures):
            if status == "429":
                messages.append(
                    board_cooldown.RateLimitNotice(
                        f"{board} rate-limited the request (HTTP 429). Wait before searching this board again, or deselect it to continue with other sources. Results already collected are retained, but may be incomplete."
                    )
                )
                continue
            if status == "403":
                detail = "blocked the request (HTTP 403). You can deselect this board and continue with other sources."
            else:
                detail = "reported a request failure. The cause was not confirmed; try this board again later."
            messages.append(
                f"{board} {detail} Results already collected are retained, but may be incomplete."
            )
        return messages


class _RateLimitObserver(logging.Handler):
    """Flag a board's HTTP 429 so its remaining searches in this run are skipped."""

    def __init__(self, board):
        super().__init__(logging.ERROR)
        self.board = board
        self.hit = False

    def emit(self, record):
        """Called by logging for each error line from this board's logger."""
        if re.search(
            r"\b(?:status(?:\s+code)?|HTTP)\s*[:=]?\s*429\b", record.getMessage(), re.I
        ):
            self.hit = True
            board_cooldown.mark_limited(self.board)


@stage("jobs.collect")
def fetch_job_vacancies(
    queries: list[str],
    locations: list[str],
    platforms: list[str],
    n_result: int = 50,
    remote: bool = False,
    posted_days_old: int = 30,
    on_progress=None,
    on_error=None,
    should_cancel=None,
    force_refresh: bool = False,
    search_filters: dict | None = None,
    on_status=None,
    adaptive=False,
    seen_postings=None,
):
    """Reuse recent complete searches; expired and failed searches are recollected.

    Steps: clean the inputs, build the cache key, then either return the cached jobs
    (cache hit) or run fetch() below, which scrapes the boards (cache miss).
    """
    # "jobspy" scrapes the selected boards; "adzuna" uses only Adzuna's API.
    provider = os.getenv("JOB_SEARCH_PROVIDER", "jobspy").lower()
    # Retired boards in saved searches are skipped, not rejected.
    platforms = [
        site for site in platforms if site not in {"greenhouse", "lever", "glassdoor"}
    ]
    if not platforms:
        raise ValueError(
            "Select at least one supported job board: LinkedIn, Indeed, SEEK, Google Jobs or Adzuna."
        )

    search_filters = search_filters or {}
    # Any filter that can drop postings after collection; without adaptive rounds
    # we over-collect (3x) so enough survive the filter.
    constrained = (
        bool(search_filters.get("exclusions"))
        or search_filters.get("work_type", "any") != "any"
        or search_filters.get("seniority", "auto") not in {"auto", "any"}
    )

    from backend.search.ingestion.adaptive import settings

    # Adaptive = collect in rounds and filter as postings arrive (web searches and the
    # playground); None = one fixed-size scrape (CLI, or the Adzuna API provider).
    adaptive_config = settings() if adaptive and provider != "adzuna" else None
    collection_limit = n_result * 3 if constrained and not adaptive_config else n_result
    from backend.search.ingestion.boards.jobspy_details import pool_factor

    # The cache key: everything that changes which postings come back. Bumping
    # "policy" invalidates every cached collection.
    parameters = {
        "screen_pool_factors": {
            site: pool_factor(site)
            for site in platforms
            if site in {"linkedin", "indeed"}
        },
        "policy": "collection-v13-relevance-stop",
        "adaptive": adaptive_config,
        "previous_postings": (
            sorted(_job_key(job) for job in (seen_postings or []))
            if adaptive_config
            else []
        ),
        "provider": provider,
        "search_filters": search_filters,
        # Preserve order: board budgets can make query/country order significant.
        "queries": queries,
        "locations": locations,
        "platforms": platforms,
        "limit": n_result,
        "remote": remote,
        "posted_days_old": posted_days_old,
    }

    # The live collection: the job boards are only called from here, and only on a
    # cache miss (or force_refresh). Returns (jobs, safe_to_cache).
    def fetch():
        errors = []  # Every problem reported; any at all stops the result being cached.
        reported = set()  # Keys of problems already reported, to skip repeats.

        def report(message):
            """Pass a problem to on_error once, and mark this collection as partial."""
            mark("partial")
            # A detail failure and later skipped batches are one rate-limit event.
            # Keep the first cause, without accumulating changing cooldown text.
            lowered = message.lower()
            board = next(
                (name for name in platforms if lowered.startswith(name.lower())), None
            )
            key = (
                (board, "rate-limit")
                if board and board_cooldown.is_rate_limit(message)
                else message
            )
            if key in reported:
                return
            reported.add(key)
            errors.append(message)
            if on_error:
                on_error(message)

        # jobspy logs board failures instead of raising; listen on its loggers so
        # those failures still reach on_error and stop the result being cached.
        handler = _ScraperFailures()
        loggers = []
        if provider != "adzuna":
            import jobspy  # Create its loggers before attaching the observer.

            # JobSpy's loggers ("JobSpy:LinkedIn", …) for the boards in this search.
            loggers = [
                logger
                for name, logger in logging.Logger.manager.loggerDict.copy().items()
                if name.startswith("JobSpy:")
                and name.split(":", 1)[1].lower()
                in {site.lower() for site in platforms}
                and isinstance(logger, logging.Logger)
            ]
        for logger in loggers:
            logger.addHandler(handler)

        try:
            # The board calls happen in here (adaptive rounds or a fixed scrape).
            jobs = _fetch_job_vacancies_uncached(
                queries,
                locations,
                platforms,
                collection_limit,
                remote,
                posted_days_old,
                on_progress,
                report if on_error or adaptive_config else None,
                should_cancel,
                **({"on_status": on_status} if on_status else {}),
                **(
                    {
                        "adaptive_config": adaptive_config,
                        "search_filters": search_filters,
                        "seen_postings": seen_postings,
                    }
                    if adaptive_config
                    else {}
                ),
            )
            # Adaptive rounds already filtered; the fixed scrape filters here and
            # trims each board back to n_result.
            if constrained and not adaptive_config:
                from backend.search.matching.filters import matches_search_filters

                counts = {}
                eligible = []
                for job in jobs:
                    source = job.get("source_platform", "unknown")
                    if (
                        matches_search_filters(job, search_filters)
                        and counts.get(source, 0) < n_result
                    ):
                        eligible.append(job)
                        counts[source] = counts.get(source, 0) + 1
                jobs = eligible

            # JobSpy logged a failure: report it (or raise, when there is no on_error).
            if handler.failed:
                messages = handler.messages()
                if not on_error:
                    raise RuntimeError(" ".join(messages))
                for message in messages:
                    report(message)
            # Only a clean run is cached, so partial results get recollected next time.
            return jobs, not errors and not handler.failed
        finally:
            # Always detach the listener, so it doesn't pile up across searches.
            for logger in loggers:
                logger.removeHandler(handler)

    start = time.perf_counter()
    # Cache hit: return stored jobs without calling fetch(). Miss or force_refresh:
    # run fetch() and store the result if it was clean.
    jobs, hit = CollectionCache().collect(
        parameters, fetch, should_cancel, force_refresh
    )
    if hit:
        # The original collection's drops were not recorded with the cache entry.
        ingestion_log.mark_cached()
    # Recheck date eligibility now, not only when the cache entry was created.
    jobs = _newest_first(_filter_recent_jobs(jobs, posted_days_old))
    if should_cancel and should_cancel():
        return []
    
    # Tell the page the results came from the cache, and how many.
    if hit and on_status:
        on_status(f"Loaded {len(jobs)} postings from the collection cache.")

    if hit and on_progress:
        on_progress(len(jobs))

    logging.getLogger(__name__).info(
        "Job collection cache_hit=%s count=%d elapsed_ms=%.1f",
        hit,
        len(jobs),
        (time.perf_counter() - start) * 1000,
    )

    return jobs


def _fetch_job_vacancies_uncached(
    queries: list[str],
    locations: list[str],
    platforms: list[str],
    n_result: int = 50,
    remote: bool = False,
    posted_days_old: int = 30,
    on_progress=None,
    on_error=None,
    should_cancel=None,
    on_status=None,
    adaptive_config=None,
    search_filters=None,
    seen_postings=None,
):
    """Fetch and normalize jobs using the configured provider.

    Three paths: the Adzuna API provider; adaptive rounds (web searches); or a single
    fixed scrape of every board (CLI).
    """
    # No location given means search worldwide.
    locations = [location.strip() for location in locations if location.strip()] or [
        "Worldwide"
    ]
    # Path 1: Adzuna's API as the only source.
    provider = os.getenv("JOB_SEARCH_PROVIDER", "jobspy").lower()
    if provider == "adzuna":
        print("Using Adzuna's direct jobs API.")
        return _fetch_adzuna_jobs(
            queries,
            locations,
            n_result,
            remote,
            posted_days_old,
            on_progress,
            on_error,
            should_cancel,
        )

    # SEEK has its own collector; the other boards ("general") go through JobSpy.
    fetched_jobs = []
    seek_platform_requested = "seek" in [platform.lower() for platform in platforms]
    # shortcut: Google Jobs and the Adzuna board run only in adaptive (web)
    # collection; the CLI path skips them (JOB_SEARCH_PROVIDER=adzuna still works there).
    general_platforms = [
        platform.lower()
        for platform in platforms
        if platform.lower() not in {"seek", "google", "adzuna"}
    ]

    print(
        f"Starting scraping for {len(queries)} keywords across {len(locations)} locations..."
    )

    location_groups = _group_apify_locations(locations)

    # Collect general-board results for the requested role and location.
    @stage("jobspy.search")
    def fetch_general(
        query: str,
        location: str,
        site: str,
        country: str,
        limit: int = n_result,
        offset=0,
    ) -> list[dict]:
        from jobspy import scrape_jobs

        if should_cancel and should_cancel():
            return []

        if on_status:
            on_status(f"{site.title()}: collecting job postings…")

        # JobSpy's search options for this one board.
        options = {
            "site_name": [site],
            "search_term": query,
            "location": None if _worldwide([location]) else location,
            "country_indeed": country,
            "results_wanted": limit,
            **({"offset": offset} if offset else {}),
            "is_remote": remote,
            # Ask JobSpy to include descriptions in its returned postings, except
            # LinkedIn: JobSpy opens all of a page's jobs back to back, which triggers
            # HTTP 429, so the app's paced, budgeted detail fetch reads those instead.
            "fetch_description": site != "linkedin",
            "description_format": "markdown",
        }

        # Indeed cannot combine remote and date filters. Local filtering below
        # still applies the requested posting age to its returned jobs.
        if posted_days_old and not (site == "indeed" and remote):
            options["hours_old"] = posted_days_old * 24
        frame = scrape_jobs(**options)

        # Pandas uses NaN/NaT for missing cells; never serialize them as text.
        records = frame.astype(object).where(frame.notna(), None).to_dict("records")
        # Convert JobSpy's rows to the app's posting fields.
        return [
            {
                "title": _text_value(item, "title", default="Unknown Title"),
                "company": _text_value(item, "company", default="Unknown Company"),
                "location": _text_value(
                    item,
                    "location",
                    default="Worldwide" if _worldwide([location]) else location,
                ),
                "description": _description_value(item),
                "company_logo": _text_value(item, "company_logo"),
                "url": _text_value(
                    item, "job_url_direct", "job_url", default="No URL provided"
                ),
                "source_platform": _text_value(item, "site", default=site),
                "work_type": "remote" if item.get("is_remote") is True else "unknown",
                "collection_country": country,
                "requested_location": location,
                "requested_locations": [location],
                "posted_at": _posted_value(item),
            }
            for item in records[:limit]
        ]

    def fetch_seek(
        query: str, search_location: str, requested_locations: list[str]
    ) -> list[dict]:
        """SEEK results with descriptions, tagged with the places they were searched for."""
        from backend.search.ingestion.boards.seek import collect

        if on_status:
            on_status("SEEK: collecting postings and descriptions…")
        rows = collect(
            query,
            "" if _worldwide(requested_locations) else search_location,
            limit=n_result,
            days=posted_days_old,
            remote=remote,
            should_cancel=should_cancel,
            on_error=on_error,
        )
        for row in rows:
            row.update(
                requested_location=search_location,
                requested_locations=requested_locations,
            )
        return rows

    # Path 2: adaptive rounds. Below, the board-specific steps are defined and then
    # handed to adaptive.collect, which decides what to fetch and when.
    if adaptive_config:
        from backend.search.ingestion import adaptive as rounds
        from backend.search.ingestion.boards import jobspy_details, google_jobs, seek
        from backend.search.matching.filters import filter_reason, work_arrangement
        from backend.search.ingestion.history import unseen_postings

        # The "remote" checkbox works like choosing the Remote work type.
        filters = dict(search_filters or {})
        if remote and filters.get("work_type", "any") == "any":
            filters["work_type"] = "remote"
        # One stream per role x board x location (x country, for Indeed).
        streams = []
        # Role-first interleaving ensures a small budget doesn't all go to one board.
        for query in dict.fromkeys(queries):
            for board in dict.fromkeys(platforms):
                for location in locations:
                    try:
                        countries = (
                            _jobspy_countries(location, board)
                            if board == "indeed"
                            else ["usa"]
                        )
                    except ValueError:
                        if on_error:
                            on_error(
                                f"{board}: unsupported search location; other sources can continue."
                            )
                            continue
                        raise
                    for country in countries:
                        streams.append(rounds.Stream(board, query, location, country))

        blocked_boards = set()  # Boards that failed for good in this search.
        reported_details = set()  # Description problems already reported.
        retried_boards = set()  # Boards already given their end-of-search retry.
        # Google Jobs pages by token, not offset: (query, location) -> next page token.
        google_tokens = {}
        # Adzuna's free tier allows few calls, so each search makes at most this many.
        try:
            adzuna_left = [max(0, int(os.getenv("ADZUNA_MAX_REQUESTS", "2")))]
        except ValueError:
            adzuna_left = [2]

        def deactivate(board, location=None):
            """Stop every stream for `board` (only those for `location`, if given)."""
            for item in streams:
                if item.board == board and location in (None, item.location):
                    item.active = False

        def cards(stream, budget):
            """Fetch the next page of job cards for one stream (adaptive's fetch_cards).

            Each board has its own branch below; a board that fails is switched off
            and reported, and an empty list is returned.
            """
            if stream.board in blocked_boards:
                stream.active = False
                return []
            if board_cooldown.remaining(stream.board):
                stream.active = False
                if on_error:
                    on_error(board_cooldown.message(stream.board))
                return []
            # Google Jobs (through SerpApi).
            if stream.board == "google":
                key = (stream.query, stream.location)
                # Past the first page with no next-page token: no more pages.
                if stream.offset and not google_tokens.get(key):
                    stream.active = False
                    return []
                worldwide = _worldwide([stream.location])
                country = "" if worldwide else _country_for_location(stream.location)
                # Skip, without spending a search, a country Google Jobs does not serve.
                if country in google_jobs.UNSUPPORTED_COUNTRIES:
                    deactivate("google", stream.location)
                    if on_error:
                        on_error(
                            f"Google Jobs is not available for {stream.location}: Google does "
                            f"not offer job search in {country.upper()}. Other boards continue."
                        )
                    return []
                try:
                    rows, google_tokens[key] = google_jobs.search_page(
                        stream.query,
                        "" if worldwide else stream.location,
                        google_tokens.get(key, ""),
                        # shortcut: unknown cities fall back to Australia here;
                        # pass an explicit country if other regions are searched.
                        country,
                    )
                # Nothing found stops only this stream; any other error stops Google entirely.
                except google_jobs.NoResults as exc:
                    stream.active = False
                    if on_error:
                        on_error(exc.args[0])
                    return []
                except google_jobs.GoogleJobsError as exc:
                    deactivate("google")
                    if on_error:
                        on_error(exc.args[0])
                    return []
                if not google_tokens[key]:
                    stream.active = False
                for row in rows:
                    # Store an absolute date: a cached "3 days ago" would never age.
                    posted = _parse_posted_at(row["posted_at"])
                    row.update(
                        posted_at=posted.isoformat() if posted else "",
                        requested_location=stream.location,
                        requested_locations=[stream.location],
                    )
                return rows
            # Adzuna's API: limited calls per search, one country per call.
            if stream.board == "adzuna":
                missing = not (api_keys.get("ADZUNA_APP_ID") and api_keys.get("ADZUNA_APP_KEY"))
                # Adzuna searches one country index; None means the country is unknown or uncovered.
                country = (
                    None
                    if _worldwide([stream.location])
                    else _country_for_location(stream.location, default=None)
                )

                def stop(message, location=None):
                    """Switch Adzuna off (for one location, or entirely) and report why."""
                    deactivate("adzuna", location)
                    if on_error:
                        on_error(message)
                    return []

                if missing:
                    return stop(
                        "Adzuna needs an app ID and key in Settings (or ADZUNA_APP_ID and ADZUNA_APP_KEY in .env); other sources can continue."
                    )
                # Out of Adzuna calls for this search: stop quietly.
                if not adzuna_left[0]:
                    deactivate("adzuna")
                    return []
                if country is None:
                    return stop(
                        f"Adzuna can't search {stream.location}: it covers only "
                        + ", ".join(sorted(ADZUNA_COUNTRIES.values()))
                        + ". Add one of these countries to the location, for example "
                        "'Berlin, Germany'. Other boards continue.",
                        stream.location,
                    )
                # Spend one call; Adzuna counts pages from 1.
                adzuna_left[0] -= 1
                try:
                    rows = _adzuna_page(
                        stream.query,
                        stream.location,
                        country,
                        stream.offset // stream.size + 1,
                        stream.size,
                        remote,
                        posted_days_old,
                    )
                except HTTPError as exc:
                    return stop(
                        board_cooldown.RateLimitNotice(
                            "Adzuna rate-limited the request (HTTP 429). Results may be incomplete."
                        )
                        if exc.code == 429
                        else f"Adzuna request failed (HTTP {exc.code}). Other sources can continue."
                    )
                except Exception:
                    return stop("Adzuna could not be reached. Other sources can continue.")
                for row in rows:
                    row["requested_locations"] = [stream.location]
                return rows
            # SEEK: one search page of cards; descriptions are read later by hydrate.
            if stream.board == "seek":

                def failure(message):
                    """Any SEEK error stops SEEK for the rest of this search."""
                    deactivate("seek")
                    if on_error:
                        on_error(message)

                rows = seek.collect(
                    stream.query,
                    "" if _worldwide([stream.location]) else stream.location,
                    limit=stream.size,
                    days=posted_days_old,
                    remote=remote,
                    should_cancel=budget.stopped,
                    on_error=failure if on_error else None,
                    start_page=stream.offset // 20 + 1,
                    page_limit=1,
                    fetch_description=False,
                )
                for row in rows:
                    row.update(
                        requested_location=stream.location,
                        requested_locations=[stream.location],
                    )
                return rows

            # LinkedIn and Indeed through JobSpy. JobSpy only logs a rate limit, so a
            # listener on its logger notices the 429.
            def fetch_page():
                return fetch_general(
                    stream.query,
                    stream.location,
                    stream.board,
                    stream.country,
                    stream.size,
                    stream.offset,
                )

            observer = _RateLimitObserver(stream.board)
            logger = logging.getLogger(_JOBSPY_LOGGERS[stream.board])
            logger.addHandler(observer)
            try:
                rows = fetch_page()
                # A rate limit is often brief: pause once, then try this page again
                # before giving up on the board for the rest of the search.
                if observer.hit and not rows and stream.board not in retried_boards:
                    retried_boards.add(stream.board)
                    deadline = time.monotonic() + RATE_LIMIT_PAUSE_SECONDS
                    while time.monotonic() < deadline and not budget.stopped():
                        time.sleep(0.2)
                    if not budget.stopped():
                        observer.hit = False
                        rows = fetch_page()
                # Still rate-limited: stop this board for the rest of the search.
                if observer.hit:
                    blocked_boards.add(stream.board)
                    deactivate(stream.board)
                return rows
            finally:
                logger.removeHandler(observer)

        def early(job):
            """Filter a card before its description is read: True keeps it.

            Checks, in order: title, location, age, then the user's filters.
            A rejected card is recorded in the drop report with its reason.
            """
            reason = ""
            # Boards match loosely ("AI Engineer" returns "Technology Associate"); keep
            # only titles that share a word with a searched role.
            if not jobspy_details.linkedin_details.title_matches(job.get("title", ""), queries):
                reason = "title does not match a searched role"
            elif not _location_matches(job.get("location", ""), locations):
                reason = "location does not match"
            # LinkedIn cards carry the original date; its job page has the repost
            # date, so LinkedIn's age is checked after the page is read.
            elif (
                posted_days_old
                and job.get("source_platform") != "linkedin"
                and not _is_recent(job.get("posted_at", ""), posted_days_old)
            ):
                reason = "posted too long ago"
            else:
                # Unknown work arrangement may need a description; don't reject it yet.
                early_filters = dict(filters)
                if work_arrangement(job) == "unknown":
                    early_filters["work_type"] = "any"
                reason = filter_reason(job, early_filters)
            if reason:
                ingestion_log.drop(job, "filter", reason)
            return not reason

        def final(job):
            """Filter a job again once its description is read: True keeps it."""
            reason = filter_reason(job, filters)
            # LinkedIn's date is known only now, from its job page.
            if not reason and posted_days_old and not _is_recent(
                job.get("posted_at", ""), posted_days_old
            ):
                reason = "posted too long ago"
            if reason:
                ingestion_log.drop(job, "filter", reason + " (after description)")
            return not reason

        def unique(jobs, previous):
            """`jobs` minus any already in `previous` or in this workspace's earlier results."""
            workspace = list(seen_postings or [])
            kept = unseen_postings(jobs, workspace + previous)
            if ingestion_log.active():
                ingestion_log.record_duplicates(
                    jobs, kept, known=previous + workspace, workspace=workspace
                )
            return kept

        def fetch_seek_detail(job, budget):
            """Read one SEEK job page's description. A SEEK rate limit is re-raised as
            the LinkedIn RateLimited error, which the shared description reader handles."""
            try:
                html = seek._request(job["url"], budget.stopped)
            except seek.SeekError as exc:
                if exc.rate_limited:
                    raise jobspy_details.linkedin_details.RateLimited() from None
                raise
            return {"description": seek.description(html) if html else ""}

        def hydrate(rows, budget):
            """Read descriptions for `rows`, board by board (adaptive's hydrate step)."""
            for board in dict.fromkeys(job["source_platform"] for job in rows):
                # Google Jobs and Adzuna rows arrive with their description (Adzuna's is
                # a snippet); there is no page to fetch.
                if board in {"google", "adzuna"}:
                    continue
                selected = [job for job in rows if job["source_platform"] == board]
                # How to read one description on this board; Indeed has none (JobSpy
                # already includes its text). Each read is counted against the budget.
                fetch = None
                if board == "linkedin":
                    fetch = lambda job: jobspy_details.linkedin_details.fetch_details(
                        jobspy_details.linkedin_details.job_id(job.get("url", ""))
                    )
                elif board == "seek":
                    fetch = lambda job: fetch_seek_detail(job, budget)
                wrapped = (
                    (lambda job, operation=fetch: budget.fetch_detail(operation, job))
                    if fetch
                    else None
                )

                def detail_error(message):
                    """A rate limit blocks the board's reads; each message is shown once."""
                    if board_cooldown.is_rate_limit(message):
                        blocked_boards.add(board)
                    # The end-of-search retry would otherwise repeat the same notice.
                    if on_error and message not in reported_details:
                        reported_details.add(message)
                        on_error(message)

                jobspy_details.hydrate(
                    board,
                    selected,
                    budget.stopped,
                    # The end-of-search retry asks a rate-limited board once more.
                    allow_network=board not in blocked_boards or budget.retrying,
                    fetch=wrapped,
                    on_error=detail_error,
                    on_status=on_status,
                    can_fetch=budget.can_detail,
                )
            return rows

        # Run the rounds with the steps defined above.
        return rounds.collect(
            streams,
            cards,
            hydrate,
            early,
            final,
            unique,
            adaptive_config,
            on_status=on_status,
            on_progress=on_progress,
            on_error=on_error,
            cancelled=should_cancel,
            # LinkedIn's paced page reads (one per 2 s) no longer hold up the rounds.
            background=("linkedin",),
            duplicate=card_duplicate,
        )

    # Path 3: one fixed scrape of every board (CLI). Below: the per-board search,
    # the list of tasks, then all tasks run in parallel.

    def fetch_limited_board(searches: list[tuple]) -> list[dict]:
        """Share a single board budget across roles, locations and countries."""
        from backend.search.ingestion.boards import jobspy_details

        if not searches:
            return []
        board = searches[0][2]
        if board_cooldown.remaining(board):
            message = board_cooldown.message(board)
            if on_status:
                on_status(message)
            if on_error:
                on_error(message)
                return []
            raise RuntimeError(message)
        # Collect a few times more cards than needed, so title screening can pick the best.
        budget = n_result * jobspy_details.pool_factor(board)
        # Listen for a rate limit, which JobSpy only logs.
        limited = _RateLimitObserver(board)
        logger = logging.getLogger(_JOBSPY_LOGGERS[board])
        logger.addHandler(limited)
        jobs = []
        try:
            for query, location, site, country in searches:
                # Stop when the budget is full, the board rate-limited, or on cancel.
                remaining = max(0, budget - len(jobs))
                if (
                    not remaining
                    or limited.hit
                    or board_cooldown.remaining(board)
                    or (should_cancel and should_cancel())
                ):
                    break
                try:
                    batch = fetch_general(query, location, site, country, remaining)
                except Exception:
                    if not on_error:
                        raise
                    on_error(
                        "A job-board search failed. Other sources may still return results; retry scraping to try again."
                    )
                    continue
                # Only usable, unique jobs consume the shared budget.
                batch = _filter_requested_locations(batch, locations)
                if board != "linkedin":
                    batch = _filter_recent_jobs(batch, posted_days_old)
                jobs = deduplicate_jobs(jobs + batch)[:budget]
        finally:
            logger.removeHandler(limited)
        # Keep the n_result best title matches, then read their descriptions.
        if on_status:
            on_status(f"{board.title()}: screening {len(jobs)} job titles…")
        jobs = jobspy_details.screen_by_title(jobs, queries, n_result)
        return jobspy_details.hydrate(
            board,
            jobs,
            should_cancel,
            allow_network=not limited.hit and not board_cooldown.remaining(board),
            on_error=on_error,
            **({"on_status": on_status} if on_status else {}),
        )

    # Build the task list: for each board, every role x location (x country for Indeed).
    tasks = []
    for site in dict.fromkeys(general_platforms):
        board_searches = []
        for location in ["Worldwide"] if _worldwide(locations) else locations:
            try:
                countries = (
                    _jobspy_countries(location, site)
                    if site == "indeed"
                    else ["usa"]
                )
            except ValueError:
                if on_error:
                    on_error(
                        f"{site} does not support the country for {location}; other boards will continue."
                    )
                    continue
                raise
            board_searches.extend(
                (query, location, site, country)
                for country in countries
                for query in queries
            )
        # Indeed and LinkedIn: one task sharing one budget. Others: one task per search.
        if site in {"indeed", "linkedin"}:
            tasks.append((fetch_limited_board, board_searches))
        else:
            tasks.extend((fetch_general, *search) for search in board_searches)
    if seek_platform_requested:
        tasks.extend(
            (fetch_seek, query, search_location, requested_locations)
            for query in queries
            for search_location, requested_locations in location_groups
        )

    # Bound concurrent board requests, including country-specific searches.
    worker_count = min(
        max(
            int(
                os.getenv("JOB_SEARCH_MAX_WORKERS", os.getenv("APIFY_MAX_WORKERS", "4"))
            ),
            1,
        ),
        8,
    )
    # Run the tasks; a failed task is reported and the others still count.
    with ThreadPoolExecutor(
        max_workers=min(worker_count, max(1, len(tasks)))
    ) as executor:
        futures = [
            submit(executor, function, *arguments) for function, *arguments in tasks
        ]
        for future in as_completed(futures):
            if should_cancel and should_cancel():
                for pending in futures:
                    pending.cancel()
                break
            try:
                fetched_jobs.extend(future.result())
                if on_progress:
                    on_progress(len(deduplicate_jobs(fetched_jobs)))
            except Exception:
                if on_error:
                    on_error(
                        "A job-board search failed. Other sources may still return results; retry scraping to try again."
                    )
                else:
                    raise

    # Apply hard location and date constraints before the vector database is
    # created, so irrelevant jobs never reach semantic matching or Claude.
    fetched_jobs = deduplicate_jobs(fetched_jobs)
    fetched_jobs = _filter_requested_locations(fetched_jobs, locations)
    fetched_jobs = _newest_first(_filter_recent_jobs(fetched_jobs, posted_days_old))
    print(f"{len(fetched_jobs)} Suitable Jobs Retrieved")
    return fetched_jobs


def posting_text(metadata):
    """The unabridged posting evaluation receives, rebuilt from a stored record's fields.

    None when the record holds no full text. Records indexed before original_content was
    dropped from metadata still carry it, and it is used as stored.
    """
    if metadata.get("original_content"):
        return metadata["original_content"]
    if not metadata.get("job_description"):
        return None
    # Same layout the older stored text used.
    return (
        f"Job Title: {metadata.get('title', '')}\n"
        f"Company: {metadata.get('company', '')}\n"
        f"Location: {metadata.get('location', '')}\n"
        f"Description: {metadata['job_description']}"
    )


def vector_record(job):
    """The text and metadata one job is embedded and stored under in ChromaDB."""
    from backend.evaluation.candidate_fit import stated_experience_years
    from backend.search.matching.filters import work_arrangement
    from backend.search.ingestion.locations import place
    from backend.search.matching.preferences import indexed_level
    from backend.search.matching.skill_years import posting_skill_years

    # Facts read from the posting by rules (no model): date, years asked for, city/country.
    posted = _parse_posted_at(str(job.get("posted_at") or ""))
    years = stated_experience_years(job.get("description") or "")
    city, country = place(job["location"])
    # Keep identifying metadata so matching results can be traced back to the original
    # job posting. The full text is stored once, as job_description; posting_text rebuilds
    # the evaluation text from it.
    metadata = {
        "company_logo": job.get("company_logo") or "",
        "job_description": job.get("description") or "",
        "embedding_text_version": "focused-v1",
        "title": job["title"] or "Unknown Title",
        "company": job["company"] or "Unknown Company",
        "location": job["location"] or "Unknown Location",
        "url": job["url"] or "No URL provided",
        "source": job["source_platform"],
        "requested_location": job.get("requested_location", job["location"]),
        "posted_at": job.get("posted_at", ""),
        # A career-pivot note is informational only; it helps Claude
        # distinguish a review candidate from an automatic exclusion.
        "pre_screen_note": job.get("pre_screen_note", ""),
        # Normalized fields for Chroma `where` filters and later ranking rules. -1 and
        # "unknown" mean not stated, never a mismatch. Rules only, no model call.
        # The search's Seniority-filter words, with senior split into lead/staff/principal;
        # a mixed-level title ("Junior to Mid") is unknown.
        "seniority_level": indexed_level(job["title"]),
        "min_years_exp": -1 if years is None else years,
        # {skill phrase: years}; a JSON string because Chroma metadata must be scalar.
        "skill_years": json.dumps(posting_skill_years(job.get("description") or "")),
        "city": city,
        "country": country,
        "work_arrangement": work_arrangement(job),
        "posted_at_ts": int(posted.timestamp()) if posted else -1,
    }

    return job_embedding_text(job), metadata


@stage("jobs.embed_index")
def vectorize_jobs_to_db(
    jobs: list,
    persist_dir: str = "./vector_db",
    shared: bool = False,
    should_cancel=None,
):
    """Embed each job description and store the job documents in ChromaDB."""
    from langchain_chroma import Chroma
    from langchain_core.documents import Document

    # One document per job: the text to embed plus its metadata.
    documents = [
        Document(page_content=text, metadata=metadata)
        for text, metadata in map(vector_record, jobs)
    ]

    # Convert all job documents into vectors and persist them for Phase 3.
    embeddings = CachedJobEmbeddings(
        models.embeddings(),
        os.getenv("JOB_EMBEDDING_CACHE_DIR", str(JOB_EMBEDDING_CACHE_DIR)),
    )

    # Shared index: add to the one index reused across searches. Otherwise build a
    # separate index for this search in `persist_dir`.
    if shared:
        from backend.search.matching.shared_index import publish

        return publish(documents, persist_dir, embeddings, should_cancel)

    vector = Chroma.from_documents(
        documents=documents, embedding=embeddings, persist_directory=persist_dir
    )

    print(
        f"{len(documents)} jobs are vectorized and succesfully stored in {persist_dir}"
    )
    return vector
