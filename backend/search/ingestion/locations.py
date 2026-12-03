"""Shared deterministic location matching; original labels remain untouched.

Curated AU metro examples, not exhaustive geographic boundaries or geocoding.
"""

import re
import unicodedata
from functools import lru_cache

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
    return f" {phrase} " in f" {text} "


@lru_cache(maxsize=4096)
def normalize(value):
    value = "".join(
        c
        for c in unicodedata.normalize("NFKD", value.casefold())
        if not unicodedata.combining(c)
    )
    value = re.sub(r"[^a-z0-9]+", " ", value).strip()
    for alias, canonical in sorted(ALIASES.items(), key=lambda pair: -len(pair[0])):
        value = re.sub(r"\b" + re.escape(alias) + r"\b", canonical, value)
    return value


COUNTRY_NAMES = {"au": "australia", "usa": "united states", "uk": "united kingdom", "nz": "new zealand"}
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
    code = next(iter(countries)) if len(countries) == 1 else ""
    country = COUNTRY_NAMES.get(code, code)
    # An unrecognized last part ("Perth, Scotland") may be a country not listed here, so an
    # AU city name alone must not decide the country.
    if len(parts) > 1 and parts[-1] not in NON_PLACES and not any(geography(parts[-1])):
        country = ""
    if len(metros) == 1:
        return next(iter(metros)), country
    words = parts[0].split() if parts else []
    # "Australia (Remote)" and "Darwin (Hybrid)" carry the arrangement, not a place.
    while words and (words[-1] in STATES | COUNTRIES | {"remote", "hybrid"} or words[-1].isdigit()):
        words.pop()
    city = " ".join(words)
    return ("" if city in NON_PLACES else city), country


def geography(text):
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
    if not any(str(x).strip() for x in requested_locations) or any(
        normalize(x) == "worldwide" for x in requested_locations
    ):
        return True
    actual = normalize(job_location or "")
    if actual in {"", "unknown", "unknown location", "not specified", "n a"}:
        return False
    ac, ast, am = geography(actual)
    for label in requested_locations:
        request = normalize(label)
        if not request:
            continue
        rc, rst, _ = geography(request)
        if rc and ac and rc.isdisjoint(ac):
            continue
        if rst and ast and rst.isdisjoint(ast):
            continue
        words = request.split()
        remote = "remote" in words
        # Remove geographic qualifiers, not arbitrary words from multiword cities.
        place = " ".join(
            w
            for w in words
            if w
            not in COUNTRIES
            | STATES
            | {"remote", "greater", "all", "area", "region", "metropolitan"}
            and not w.isdigit()
        )
        if remote and not contains(actual, "remote"):
            continue
        if place in METROS:
            if place in am:
                return True
        elif place:
            if contains(actual, place):
                return True
        elif rst:
            if bool(rst & ast):
                return True
        elif rc:
            if bool(rc & ac):
                return True
        elif remote:
            return True
    return False
