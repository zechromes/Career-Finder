"""Shared screening and cached descriptions for the supported JobSpy boards."""

from backend.observability import stage
import os
import logging

from backend.paths import JOB_DESCRIPTION_CACHE_DIR
from backend.search.ingestion.boards import linkedin_details
from backend.search.ingestion import board_cooldown
from backend.search.ingestion.adaptive import RETRY_FLAG

# Re-exported: the same title screening is used for every board.
screen_by_title = linkedin_details.screen_by_title


def pool_factor(board):
    """How many cards to collect per description read (1-5); a bigger pool lets title
    screening pick better jobs. Set by JOBSPY_SCREEN_POOL_FACTOR, else 3
    (LinkedIn has its own default)."""
    configured = os.getenv("JOBSPY_SCREEN_POOL_FACTOR")
    if configured is None:
        return linkedin_details.pool_factor() if board == "linkedin" else 3
    try:
        return min(5, max(1, int(configured)))
    except ValueError:
        return 3


class DescriptionCache(linkedin_details.DescriptionCache):
    """The LinkedIn description cache, with its own folder and lifetime (default 7 days)
    for the other boards."""

    def __init__(self, directory=None, ttl=None, **kwargs):
        if ttl is None:
            try:
                ttl = int(os.getenv("JOBSPY_DESCRIPTION_CACHE_TTL_SECONDS", "604800"))
            except ValueError:
                ttl = 604800
        super().__init__(
            directory
            or os.getenv("JOBSPY_DESCRIPTION_CACHE_DIR")
            or JOB_DESCRIPTION_CACHE_DIR,
            ttl,
            **kwargs,
        )


@stage("jobs.descriptions")
def hydrate(
    board,
    jobs,
    should_cancel=None,
    *,
    allow_network=True,
    on_error=None,
    cache=None,
    fetch=None,
    on_status=None,
    can_fetch=None,
):
    """Use inline text, then cache, then supported details; retain incomplete rows."""
    # Defaults: the board's description cache, and for LinkedIn its detail-page fetcher.
    # Other boards have no fetcher unless one is passed in.
    if cache is None:
        cache = (
            linkedin_details.DescriptionCache()
            if board == "linkedin"
            else DescriptionCache()
        )
    if fetch is None:
        if board == "linkedin":
            fetch = lambda job: linkedin_details.fetch_details(
                linkedin_details.job_id(job.get("url", ""))
            )
    # `limited` turns True after a rate limit; no more requests are sent after that.
    limited = not allow_network
    label = {
        "linkedin": "LinkedIn",
        "indeed": "Indeed",
        "seek": "SEEK",
    }[board]
    reported = set()

    def report(message):
        """Report each distinct problem once, to the caller or to JobSpy's error log."""
        if message not in reported:
            reported.add(message)
            if on_error:
                on_error(message)
            else:
                logging.getLogger("JobSpy:" + label).error(message)

    # Counters for the progress message: looked at, have a description, came from cache.
    checked = ready = reused = 0

    def progress():
        """Show the counters, unless the search was cancelled."""
        if on_status and not (should_cancel and should_cancel()):
            on_status(
                f"{label}: loading descriptions — {checked}/{len(jobs)} checked, {ready} ready ({reused} cached)."
            )

    progress()
    for job in jobs:
        if should_cancel and should_cancel():
            break
        # The cache key: LinkedIn's job number, or "board:url" for other boards.
        url = job.get("url", "")
        if board == "linkedin":
            identifier = linkedin_details.job_id(url)
        elif url and url != "No URL provided":
            identifier = f"{board}:{url}"
        else:
            identifier = None
        # 1. The card already has a description: cache it and move on.
        if job.get("description"):
            if identifier:
                cache.put(identifier, job)
            checked += 1
            ready += 1
            if checked % 5 == 0:
                progress()
            continue
        # 2. Try the cache.
        details = cache.get(identifier) if identifier else None
        if details:
            reused += 1
        # Not cached and the read limit is used up: leave this card for later.
        if not details and can_fetch and not can_fetch():
            checked += 1
            continue
        # 3. Otherwise request the description from the board, unless rate-limited.
        can_request = not details and bool(fetch and identifier)
        if can_request and not limited and board_cooldown.remaining(board):
            limited = True
            report(board_cooldown.message(board))
        # Not empty, just unread: skipped after a 429 or the request failed.
        unread = can_request and limited
        if can_request and not limited:
            try:
                details = fetch(job)
            except linkedin_details.RateLimited:
                unread = True
                limited = True
                board_cooldown.mark_limited(board)
                report(
                    board_cooldown.RateLimitNotice(
                        f"{label} rate-limited description requests (HTTP 429). Remaining detail requests were skipped; results may be incomplete."
                    )
                )
            except Exception:
                unread = True
                report(
                    f"{label} description request failed. Partial results are retained; collection may be incomplete."
                )
            if details:
                cache.put(identifier, details)
        # Copy what was found onto the card: description, date, logo, and the oldest
        # fetch time (so cached text can't make the card look newer than it is).
        if details and details.get("description"):
            ready += 1
            job["description"] = details["description"]
            if details.get("posted_at"):
                job["posted_at"] = details["posted_at"]
            if details.get("fetched_at"):
                job["collection_fetched_at"] = min(
                    job.get("collection_fetched_at", details["fetched_at"]),
                    details["fetched_at"],
                )
            if details.get("company_logo") and not job.get("company_logo"):
                job["company_logo"] = details["company_logo"]
        elif not limited:
            report(
                f"{label} descriptions are unavailable for some selected jobs. Partial results are retained; collection may be incomplete."
            )
        # Mark unread cards so the collector retries them before the search ends.
        if unread and not job.get("description"):
            job[RETRY_FLAG] = True
        checked += 1
        if checked % 5 == 0:
            progress()
    progress()
    return jobs
