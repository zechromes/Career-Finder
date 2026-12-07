"""Posting fields, age and location filters, identity and deduplication."""

import re
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from difflib import SequenceMatcher
from email.utils import parsedate_to_datetime
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from backend.observability import stage
from backend.search.ingestion import ingestion_log


def _text_value(item: dict, *keys: str, default: str = "") -> str:
    """Read the first useful text value across actor-specific field names."""
    # Boards return text, lists or nested objects; turn each shape into one string.
    for key in keys:
        value = item.get(key)
        # A list becomes "a, b, c" (using each object's label/name/text).
        if isinstance(value, list):
            parts = []
            for part in value:
                if isinstance(part, dict):
                    part = part.get("label") or part.get("name") or part.get("text")
                if part:
                    parts.append(str(part))
            value = ", ".join(parts)
        # An object becomes its first text-like field.
        elif isinstance(value, dict):
            value = (
                value.get("label")
                or value.get("name")
                or value.get("text")
                or value.get("location")
            )
        if value:
            return str(value).strip()
    return default


def _description_value(item):
    """Prefer the richest description across board-specific response fields."""
    values = [
        _text_value(item, key)
        for key in (
            "description",
            "jobDescription",
            "jobDescriptionText",
            "descriptionText",
            "descriptionHtml",
            "description_html",
            "job_description",
            "job_description_html",
        )
    ]
    # Longest once HTML tags are ignored, so markup doesn't make a short one look rich.
    return max(values, key=lambda value: len(re.sub(r"<[^>]+>", "", value)), default="")


def _posted_value(item: dict) -> str:
    """Read common publication-date fields from different job sources."""
    return _text_value(
        item,
        "posted_at",
        "postedAt",
        "date_posted",
        "datePosted",
        "publishedAt",
        "published",
        "published_date",
        "listingDate",
        "posted",
        "created",
        "createdAt",
        "date",
    )


def _parse_posted_at(posted_at: str) -> datetime | None:
    """Parse absolute and relative dates returned by job-board scrapers."""
    if not posted_at:
        return None
    text = posted_at.strip().lower()
    # Try, in order: an ISO date ("2026-11-30T10:00Z"), an email-style date
    # ("Mon, 30 Nov 2026 10:00:00 GMT"), then relative words ("3 days ago").
    try:
        posted = datetime.fromisoformat(text.replace("z", "+00:00"))
    except ValueError:
        try:
            posted = parsedate_to_datetime(text)
        except (TypeError, ValueError, OverflowError):
            now = datetime.now(timezone.utc)
            if text in {"today", "just now", "just posted"}:
                return now
            if text == "yesterday":
                return now - timedelta(days=1)
            match = re.search(r"(\d+)\s*(minute|hour|day|week|month)s?\s*ago", text)
            if match:
                amount = int(match.group(1))
                unit = match.group(2)
                delta = {
                    "minute": timedelta(minutes=amount),
                    "hour": timedelta(hours=amount),
                    "day": timedelta(days=amount),
                    "week": timedelta(weeks=amount),
                    "month": timedelta(days=amount * 30),
                }[unit]
                return now - delta
            return None  # Unrecognized format.
    # Dates without a time zone are taken as UTC; all results are returned in UTC.
    if posted.tzinfo is None:
        posted = posted.replace(tzinfo=timezone.utc)
    return posted.astimezone(timezone.utc)


def _is_recent(posted_at: str, days_old: int) -> bool:
    """Return true when a source date is inside the selected age window."""
    posted = _parse_posted_at(posted_at)
    if posted is None:
        # Keep undated records because some boards omit publication metadata.
        return True
    # Compare calendar days: JobSpy gives date-only values (midnight), so a job
    # listed 7 days ago would otherwise fall hours outside a 7-day window.
    return posted.date() >= (datetime.now(timezone.utc) - timedelta(days=days_old)).date()


def _newest_first(jobs: list[dict]) -> list[dict]:
    """Put dated postings first while keeping undated records at the end."""
    # Undated postings sort as the earliest possible date, so they land last.
    return sorted(
        jobs,
        key=lambda job: _parse_posted_at(job.get("posted_at", ""))
        or datetime.min.replace(tzinfo=timezone.utc),
        reverse=True,
    )


@stage("jobs.filter_age")
def _filter_recent_jobs(jobs: list[dict], days_old: int) -> list[dict]:
    """Apply the requested posting-age filter after source normalization."""
    if days_old == 0:
        return jobs  # 0 means "any age".
    recent = [job for job in jobs if _is_recent(job.get("posted_at", ""), days_old)]
    # Record each removed posting in the drop report.
    if ingestion_log.active():
        kept = {id(job) for job in recent}
        for job in jobs:
            if id(job) not in kept:
                ingestion_log.drop(job, "filter", "posted too long ago")
    removed = len(jobs) - len(recent)
    if removed:
        print(f"Removed {removed} jobs older than {days_old} day(s).")
    return recent


# Recognize location inputs that request unrestricted geographic collection.
def _worldwide(locations: list[str]) -> bool:
    return not any(location.strip() for location in locations) or any(
        location.strip().casefold() == "worldwide" for location in locations
    )


def _location_matches(job_location: str, requested_locations: list[str]) -> bool:
    """Kept for older callers; the matching rules live in locations.py."""
    from backend.search.ingestion.locations import location_matches

    return location_matches(job_location, requested_locations)


@stage("jobs.filter_location")
def _filter_requested_locations(
    jobs: list[dict], requested_locations: list[str]
) -> list[dict]:
    """Remove provider spillover before jobs are embedded or evaluated."""
    filtered = [
        job
        for job in jobs
        if _location_matches(job.get("location", ""), requested_locations)
    ]
    removed = len(jobs) - len(filtered)
    if removed:
        print(
            f"Removed {removed} jobs with unmatched or unknown locations before vectorization."
        )
    return filtered


def _canonical_url(value: str) -> str:
    """Remove tracking parameters so the same posting has one identity."""
    value = (value or "").strip()
    if not value or value.lower().startswith("no url"):
        return ""
    try:
        parts = urlsplit(value)
        # Not a full URL: just lower-case it and drop a trailing slash.
        if not parts.netloc:
            return value.lower().rstrip("/")
        # Drop tracking parameters (utm_*, trk*, ref*, source*) and the #fragment;
        # lower-case the scheme and host, where case never matters.
        query = [
            (key, val)
            for key, val in parse_qsl(parts.query, keep_blank_values=True)
            if not key.lower().startswith(("utm_", "trk", "ref", "source"))
        ]
        return urlunsplit(
            (
                parts.scheme.lower(),
                parts.netloc.lower(),
                parts.path.rstrip("/"),
                urlencode(query),
                "",
            )
        )
    except ValueError:
        return value.lower().rstrip("/")


def _job_key(job: dict) -> str:
    """Build a stable key, preferring the source URL over text fields."""
    url = _canonical_url(job.get("url", ""))
    if url:
        return f"url:{url}"
    # No link: fall back to title, company and location.
    fields = (job.get("title", ""), job.get("company", ""), job.get("location", ""))
    return "text:" + "|".join(
        re.sub(r"\s+", " ", str(field)).strip().lower() for field in fields
    )


# Legal endings ignored when comparing company names ("Acme Pty Ltd" = "Acme").
_COMPANY_SUFFIX = re.compile(
    r"\b(pty|ltd|limited|inc|incorporated|llc|plc|corp|corporation|co|group)\b"
)


def _board_identity(row: dict) -> tuple[str, str, str]:
    """(company, title, city) in a comparable form: lower-case, no punctuation,
    company without its legal ending, city from the first comma part of the location."""
    normalize = lambda value: " ".join(re.sub(r"[^\w]+", " ", str(value).casefold()).split())
    company = " ".join(_COMPANY_SUFFIX.sub(" ", normalize(row.get("company", ""))).split())
    city = normalize(str(row.get("location", "")).split(",")[0])
    return company, normalize(row.get("title", "")), city


def same_job_on_two_boards(a: dict, b: dict) -> bool:
    """Same company (legal suffix ignored), title and city on two different boards.

    Boards format one posting differently, so descriptions rarely match. Two identical
    openings at one employer and city would merge, but only when one comes from each
    board; within a board, distinct links always stay separate."""
    # Only compare postings known to come from two different boards.
    boards = a.get("source_platform"), b.get("source_platform")
    if not all(boards) or boards[0] == boards[1]:
        return False
    (company, title, city), (other_company, other_title, other_city) = (
        _board_identity(a),
        _board_identity(b),
    )
    # "Sydney" matches "Sydney NSW".
    return bool(
        company
        and title
        and city
        and other_city
        and (company, title) == (other_company, other_title)
        and (city.startswith(other_city) or other_city.startswith(city))
    )


def card_duplicate(job: dict, others: list[dict]) -> dict | None:
    """Before a description is fetched: a kept posting from another board for the same job."""
    return next(
        (other for other in others if other.get("description") and same_job_on_two_boards(job, other)),
        None,
    )


def deduplicate_jobs(jobs: list[dict]) -> list[dict]:
    """Keep one copy of each posting returned by overlapping searches."""
    # Pass 1: the same link (or the same title/company/location when there's no link).
    unique = {}
    for job in jobs:
        key = _job_key(job)
        existing = unique.get(key)
        # Prefer the record with a real description or URL when two records
        # have the same fallback identity.
        if existing is None or len(job.get("description", "")) > len(
            existing.get("description", "")
        ):
            unique[key] = job
    # Pass 2: cross-board duplicates need matching role/employer/location plus highly
    # similar descriptions. Do not merge distinct openings on title alone.
    grouped = {}
    normalize = lambda value: re.sub(r"[^\w]+", " ", str(value).casefold()).strip()
    for job in unique.values():
        identity = tuple(
            normalize(job.get(field, "")) for field in ("company", "title", "location")
        )
        description = normalize(job.get("description", ""))
        group = grouped.setdefault(identity, [])
        # A duplicate: same company/title/location and descriptions at least 95% alike
        # (only checked when the description has 100+ characters).
        duplicate = next(
            (
                existing
                for existing in group
                if all(identity)
                and len(description) >= 100
                and SequenceMatcher(
                    None,
                    description,
                    normalize(existing.get("description", "")),
                    autojunk=False,
                ).ratio()
                >= 0.95
            ),
            None,
        )
        # Keep whichever copy has the longer description.
        if duplicate is None:
            group.append(job)
        elif len(job.get("description", "")) > len(duplicate.get("description", "")):
            group[group.index(duplicate)] = job
    # Pass 3: the same job on two boards (same_job_on_two_boards), again keeping
    # the copy with the longer description.
    result = []
    # Only postings with the same company and title can be one job on two boards.
    candidates = defaultdict(list)
    for job in (job for group in grouped.values() for job in group):
        key = _board_identity(job)[:2]
        position = next(
            (i for i in candidates[key] if same_job_on_two_boards(job, result[i])), None
        )
        if position is None:
            candidates[key].append(len(result))
            result.append(job)
        elif len(job.get("description", "")) > len(result[position].get("description", "")):
            result[position] = job
    removed = len(jobs) - len(result)
    if removed:
        print(f"Removed {removed} duplicate job postings before matching.")
    return result
