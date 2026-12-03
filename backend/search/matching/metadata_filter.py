"""Pre-Retrieval: normalize the user's side with ingestion's rules and build a Chroma `where`.

Only non-negotiable preferences filter: location, work arrangement and freshness. An unknown
value in the index ("" place, "unknown" arrangement, posted_at_ts -1) keeps the job; only a
stated mismatch excludes it. Seniority and years never filter (on labelled cases a level rule
removed 7 of 43 relevant jobs); they are passed forward to post-retrieval instead.
"""

import time
import uuid

from backend.evaluation.candidate_fit import experience_context
from backend.search.matching.filters import work_arrangement
from backend.search.ingestion.locations import place

# The record field each clause reads, named in a dropped job's reason.
FIELDS = {"location": "location", "work arrangement": "work_arrangement", "freshness": "posted_at"}


def user_metadata(profile=None, locations=(), work_type="any", posted_days_old=0, now=None):
    """The user's preferences and profile as the same lowercase values the index stores."""
    profile = profile or {}
    places = []
    for location in locations:
        city, country = place(location)
        if (city or country) and dict(city=city, country=country) not in places:
            places.append(dict(city=city, country=country))
    years, _ = experience_context("", profile)
    now = time.time() if now is None else now
    return dict(
        places=places,
        # The ingestion rule; "any" reads as "unknown", which filters nothing.
        work_arrangement=work_arrangement({"work_type": work_type}),
        posted_after_ts=int(now - posted_days_old * 86400) if posted_days_old else None,
        years_exp=None if years is None else int(years),
        target_seniority=profile.get("career_level") or "unknown",
    )


def _all(clauses):
    """Chroma's $and needs two or more clauses."""
    if not clauses:
        return None
    return clauses[0] if len(clauses) == 1 else {"$and": clauses}


def where_clauses(user):
    """Named Chroma clauses, each keeping unknown values; empty when nothing is non-negotiable."""
    clauses = {}
    places = []
    for spot in user["places"]:
        here = _all([{key: {"$in": [value, ""]}} for key, value in spot.items() if value])
        # A remote job based in another city is still workable, within the same country.
        anywhere = {"work_arrangement": "remote"}
        if spot["country"]:
            anywhere = _all([anywhere, {"country": {"$in": [spot["country"], ""]}}])
        places.append({"$or": [here, anywhere]})
    if places:
        clauses["location"] = places[0] if len(places) == 1 else {"$or": places}
    if user["work_arrangement"] != "unknown":
        clauses["work arrangement"] = {
            "work_arrangement": {"$in": [user["work_arrangement"], "unknown"]}
        }
    if user["posted_after_ts"] is not None:
        clauses["freshness"] = {
            "$or": [{"posted_at_ts": {"$gte": user["posted_after_ts"]}}, {"posted_at_ts": -1}]
        }
    return clauses


def where(clauses):
    return _all(list(clauses.values()))


def preview(records, clauses):
    """Every clause each record fails, run by an in-memory Chroma: the engine retrieval uses."""
    import chromadb
    from chromadb.config import Settings

    client = chromadb.EphemeralClient(Settings(anonymized_telemetry=False))
    store = client.create_collection(f"prefilter-{uuid.uuid4().hex}")
    try:
        ids = [str(index) for index in range(len(records))]
        store.add(ids=ids, embeddings=[[0.0] for _ in ids], metadatas=records)
        reasons = [[] for _ in ids]
        for name, clause in clauses.items():
            kept = set(store.get(where=clause, include=[])["ids"])
            for index, record in enumerate(records):
                if str(index) not in kept:
                    reasons[index].append(f"{name} ({record.get(FIELDS[name]) or 'none'})")
        return reasons
    finally:
        client.delete_collection(store.name)
