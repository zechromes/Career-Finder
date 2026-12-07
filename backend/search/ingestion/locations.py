"""Shared deterministic location matching; original labels remain untouched.

Curated AU metro examples, not exhaustive geographic boundaries or geocoding.
"""

import re
import unicodedata
from functools import lru_cache

# Long place names replaced by one short code, so "New South Wales" and "NSW" compare equal.
ALIASES = {
    "new south wales": "nsw",
    "victoria": "vic",
    "queensland": "qld",
    "western australia": "wa",
    "south australia": "sa",
    "tasmania": "tas",
    "northern territory": "nt",
    "australian capital territory": "act",
    "united states of america": "usa",
    "united states": "usa",
    "united kingdom": "uk",
    "new zealand": "nz",
    "australia": "au",
}
# Australian state codes, and the country codes/names this file recognizes.
STATES = {"nsw", "vic", "qld", "wa", "sa", "tas", "nt", "act"}
COUNTRIES = {
    "au",
    "usa",
    "uk",
    "nz",
    "canada",
    "india",
    "singapore",
    "japan",
    "germany",
    "france",
}
# Conservative known metro relationships; specific suburb requests stay specific.
# City -> (its state, suburbs that count as that city).
METROS = {
    "sydney": (
        "nsw",
        ("parramatta", "chatswood", "north sydney", "sydney olympic park"),
    ),
    "melbourne": ("vic", ("clayton", "dandenong", "docklands", "southbank")),
    "brisbane": ("qld", ("fortitude valley", "south brisbane")),
    "perth": ("wa", ("fremantle", "joondalup")),
    "adelaide": ("sa", ("port adelaide",)),
    "hobart": ("tas", ()),
    "darwin": ("nt", ()),
    "canberra": ("act", ()),
}


def contains(text, phrase):
    """Whole-word match: "perth" is in "perth wa" but not in "perthshire"."""
    return f" {phrase} " in f" {text} "


@lru_cache(maxsize=4096)
def normalize(value):
    """Lower-case, accent-free words separated by single spaces, with ALIASES applied
    ("São Paulo" -> "sao paulo", "Sydney, New South Wales" -> "sydney nsw")."""
    # Remove accents.
    value = "".join(
        c
        for c in unicodedata.normalize("NFKD", value.casefold())
        if not unicodedata.combining(c)
    )
    # Punctuation becomes spaces.
    value = re.sub(r"[^a-z0-9]+", " ", value).strip()
    # Longest names first, so "united states of america" wins over "united states".
    for alias, canonical in sorted(ALIASES.items(), key=lambda pair: -len(pair[0])):
        value = re.sub(r"\b" + re.escape(alias) + r"\b", canonical, value)
    return value


# Codes turned back into full names for stored metadata.
COUNTRY_NAMES = {"au": "australia", "usa": "united states", "uk": "united kingdom", "nz": "new zealand"}
# Location labels that name no actual place.
NON_PLACES = {"remote", "worldwide", "anywhere", "unknown", "unknown location"}


def place(location):
    """Lowercase (city, country) for exact Chroma filters; "" where the label does not say.

    A recognized AU city named anywhere wins ("Osborne Park, Perth WA" and "Greater Sydney
    Area" give perth and sydney); otherwise the city is the first comma part without state,
    country or postcode. The country is filled only when stated, or implied by an AU state
    or city, never guessed.
    """
    parts = [normalize(part) for part in str(location or "").split(",") if part.strip()]
    countries, _, metros = geography(" ".join(parts))
    # Use the country only when exactly one is found.
    code = next(iter(countries)) if len(countries) == 1 else ""
    country = COUNTRY_NAMES.get(code, code)
    # An unrecognized last part ("Perth, Scotland") may be a country not listed here, so an
    # AU city name alone must not decide the country.
    if len(parts) > 1 and parts[-1] not in NON_PLACES and not any(geography(parts[-1])):
        country = ""
    # One known city found anywhere in the label: that's the city.
    if len(metros) == 1:
        return next(iter(metros)), country
    # Otherwise take the first comma part, trimming trailing state, country and postcode.
    words = parts[0].split() if parts else []
    # "Australia (Remote)" and "Darwin (Hybrid)" carry the arrangement, not a place.
    while words and (words[-1] in STATES | COUNTRIES | {"remote", "hybrid"} or words[-1].isdigit()):
        words.pop()
    city = " ".join(words)
    return ("" if city in NON_PLACES else city), country


def geography(text):
    """(countries, states, known cities) named in normalized `text`.

    An AU city or state implies the country "au" when no country is stated.
    """
    words = set(text.split())
    states = words & STATES
    countries = words & COUNTRIES
    metros = set()
    for city, (state, suburbs) in METROS.items():
        if contains(text, city) or any(contains(text, suburb) for suburb in suburbs):
            # Explicit foreign country/state takes precedence over an AU place-name inference.
            if (not countries or countries == {"au"}) and (
                not states or state in states
            ):
                metros.add(city)
                states.add(state)
    if states and not countries:
        countries.add("au")
    return countries, states, metros


def location_matches(job_location, requested_locations):
    """Whether a job's location satisfies any of the user's requested locations."""
    # No location asked for, or "Worldwide": every job matches.
    if not any(str(x).strip() for x in requested_locations) or any(
        normalize(x) == "worldwide" for x in requested_locations
    ):
        return True
    # A job with no usable location can't be shown to match.
    actual = normalize(job_location or "")
    if actual in {"", "unknown", "unknown location", "not specified", "n a"}:
        return False
    actual_countries, actual_states, actual_metros = geography(actual)
    # The job matches if it fits any one request.
    for label in requested_locations:
        request = normalize(label)
        if not request:
            continue
        # Rule out a request in a different country or state.
        countries, states, _ = geography(request)
        if countries and actual_countries and countries.isdisjoint(actual_countries):
            continue
        if states and actual_states and states.isdisjoint(actual_states):
            continue
        words = request.split()
        remote = "remote" in words
        # Remove geographic qualifiers, not arbitrary words from multiword cities.
        requested_place = " ".join(
            w
            for w in words
            if w
            not in COUNTRIES
            | STATES
            | {"remote", "greater", "all", "area", "region", "metropolitan"}
            and not w.isdigit()
        )
        # A "remote" request needs a job that says remote.
        if remote and not contains(actual, "remote"):
            continue
        # Then compare the most specific thing the request names: a known city (with its
        # suburbs), another place name, a state, a country, or just "remote".
        if requested_place in METROS:
            if requested_place in actual_metros:
                return True
        elif requested_place:
            if contains(actual, requested_place):
                return True
        elif states:
            if states & actual_states:
                return True
        elif countries:
            if countries & actual_countries:
                return True
        elif remote:
            return True
    return False
