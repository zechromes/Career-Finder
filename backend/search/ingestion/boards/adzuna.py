"""Adzuna's direct jobs API: country indexes and page fetches."""

import json
import os
from concurrent.futures import ThreadPoolExecutor, as_completed
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from backend import api_keys
from backend.observability import submit
from backend.search.ingestion.postings import (
    _description_value,
    _filter_recent_jobs,
    _filter_requested_locations,
    _newest_first,
    _posted_value,
    _text_value,
    _worldwide,
    deduplicate_jobs,
)


# Adzuna exposes separate job indexes per country, without a global endpoint.
ADZUNA_COUNTRIES = {
    "at": "Austria",
    "au": "Australia",
    "be": "Belgium",
    "br": "Brazil",
    "ca": "Canada",
    "ch": "Switzerland",
    "de": "Germany",
    "es": "Spain",
    "fr": "France",
    "gb": "United Kingdom",
    "in": "India",
    "it": "Italy",
    "mx": "Mexico",
    "nl": "Netherlands",
    "nz": "New Zealand",
    "pl": "Poland",
    "sg": "Singapore",
    "us": "United States",
    "za": "South Africa",
}


def _country_for_location(location: str, default: str | None = "") -> str | None:
    """Map a location to a two-letter country code (Adzuna's country path).

    A country named in any comma part wins, for example "Berlin, Germany". When
    nothing matches, `default` is returned; the empty-string default keeps the
    configured fallback (ADZUNA_COUNTRY, else Australia).
    """
    text = location.lower()
    # 1. A country name as a whole comma part, checked from the end.
    names = {name.casefold(): code for code, name in ADZUNA_COUNTRIES.items()}
    for part in reversed([part.strip() for part in text.split(",")]):
        if part in names:
            return names[part]
    # 2. A well-known city, state or country name anywhere in the text.
    country_codes = {
        "au": ("australia", "sydney", "melbourne", "brisbane", "perth", "adelaide"),
        "us": (
            "united states",
            "usa",
            "florida",
            "new york",
            "california",
            "texas",
            "seattle",
            "chicago",
        ),
        "gb": ("united kingdom", "uk", "england", "london", "manchester"),
        "ca": ("canada", "toronto", "vancouver", "montreal"),
        "nz": ("new zealand", "auckland", "wellington"),
        "sg": ("singapore",),
    }
    for code, terms in country_codes.items():
        if any(term in text for term in terms):
            return code
    # 3. Nothing recognized.
    if default == "":
        return os.getenv("ADZUNA_COUNTRY", "au").lower()
    return default


def _adzuna_page(
    query, location, country, page, size, remote, posted_days_old, label=""
):
    """One page of Adzuna results; descriptions are Adzuna's snippet, not full text."""
    # Search terms and options, newest jobs first, at most 50 per page.
    params = {
        "app_id": api_keys.get("ADZUNA_APP_ID"),
        "app_key": api_keys.get("ADZUNA_APP_KEY"),
        "results_per_page": min(max(size, 1), 50),
        "what": f"{query} remote" if remote else query,
        "content-type": "application/json",
        "sort_by": "date",
    }
    if location:
        params["where"] = location
    if posted_days_old:
        params["max_days_old"] = posted_days_old
    endpoint = (
        f"https://api.adzuna.com/v1/api/jobs/{country}/search/{page}?{urlencode(params)}"
    )
    request = Request(endpoint, headers={"User-Agent": "CareerTracker/1.0"})
    with urlopen(request, timeout=20) as response:
        payload = json.loads(response.read().decode("utf-8"))
    # Convert each result to the app's posting fields. `label` is the location shown
    # when Adzuna gives none.
    label = label or location
    return [
        {
            "title": _text_value(item, "title", default="Unknown Title"),
            "company": _text_value(
                item.get("company", {}), "display_name", default="Unknown Company"
            ),
            "location": _text_value(
                item.get("location", {}), "display_name", default=label
            ),
            "description": _description_value(item),
            "company_logo": _text_value(
                item, "company_logo", "companyLogo", "companyLogoUrl", "logoUrl"
            ),
            "url": _text_value(item, "redirect_url", default="No URL provided"),
            "source_platform": "adzuna",
            "requested_location": location or label,
            "posted_at": _posted_value(item),
        }
        for item in payload.get("results", [])
    ]


def _fetch_adzuna_jobs(
    queries: list[str],
    locations: list[str],
    n_result: int,
    remote: bool,
    posted_days_old: int,
    on_progress=None,
    on_error=None,
    should_cancel=None,
) -> list[dict]:
    """Fetch jobs through Adzuna's JSON API without starting scraper actors."""
    app_id = api_keys.get("ADZUNA_APP_ID")
    app_key = api_keys.get("ADZUNA_APP_KEY")
    if not app_id or not app_key:
        raise ValueError(
            "Set ADZUNA_APP_ID and ADZUNA_APP_KEY to use the Adzuna search provider."
        )

    # "Worldwide" searches every Adzuna country, since Adzuna has no global search.
    worldwide = _worldwide(locations)
    search_locations = list(ADZUNA_COUNTRIES) if worldwide else locations

    # Fetch one configured search unit so failures can be isolated from other sources.
    def fetch_one(query: str, location: str) -> list[dict]:
        if should_cancel and should_cancel():
            return []
        country = location if worldwide else _country_for_location(location)
        return _adzuna_page(
            query,
            "" if worldwide else location,
            country,
            1,
            n_result,
            remote,
            posted_days_old,
            label=ADZUNA_COUNTRIES[location] if worldwide else location,
        )

    # Run every role x location search at once (up to 8 at a time). A failed search is
    # reported and skipped; the others still count.
    jobs = []
    with ThreadPoolExecutor(
        max_workers=min(8, max(1, len(queries) * len(search_locations)))
    ) as executor:
        futures = [
            submit(executor, fetch_one, query, location)
            for query in queries
            for location in search_locations
        ]
        for future in as_completed(futures):
            if should_cancel and should_cancel():
                for pending in futures:
                    pending.cancel()
                break
            try:
                jobs.extend(future.result())
                if on_progress:
                    on_progress(len(deduplicate_jobs(jobs)))
            except Exception:
                if on_error:
                    on_error(
                        "A job search failed. Partial results are retained; retry scraping to try again."
                    )
                else:
                    raise
    # Remove duplicates, jobs outside the requested places, and jobs that are too old.
    jobs = deduplicate_jobs(jobs)
    jobs = _filter_requested_locations(jobs, locations)
    return _newest_first(_filter_recent_jobs(jobs, posted_days_old))
