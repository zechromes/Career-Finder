"""Playground post-retrieval funnel: six steps from Retrieval's ranked list to the shortlist.

1 deduplicate, 2 multiply each RRF score by a seniority multiplier and re-sort (so buried
junior roles reach the rerank pool), 3 cap the rerank pool, 4 cross-encoder score normalized
to [0, 1] (sigmoid), 5 final = rerank x seniority (+ skill adjustment), sort and cut, 6 hydrate
the full posting for the shortlist only. Multipliers are untuned.

years_rule: both rules apply the overall years multiplier (the posting's largest stated years
vs relevant years). "skill_score" adds skill_years.skill_adjustment on top; "skill_penalty"
also takes the lowest per-skill step, so the stricter of overall and per-skill wins.
"""

import copy
import json
import math

from backend.search.matching import rerank
from backend.search.ingestion.collection import posting_text
from backend.search.matching.retrieval import posting_key
from backend.search.matching.skill_years import candidate_skill_years, skill_adjustment, skill_matches, skill_penalty, years_step

# Seniority levels as numbers, so a job's level can be compared with the candidate's.
LEVEL_RANK = {
    "intern": 0, "entry": 1, "junior": 1, "graduate": 1, "mid": 2,
    "senior": 3, "lead": 4, "staff": 4, "principal": 5,
}


def seniority_multiplier(job_level, job_min_years, cand_level, cand_years):
    """min(level, years) multiplier; an unknown side on either rule leaves it at 1.0."""
    # Level rule: how many levels above the candidate the job sits.
    level = 1.0
    job, cand = LEVEL_RANK.get(str(job_level or "").lower()), LEVEL_RANK.get(str(cand_level or "").lower())
    if job is not None and cand is not None:
        gap = job - cand
        # Steep, so a mid/senior/lead role cannot outscore a relevant entry-level match on a
        # cross-encoder drop-off alone.
        level = 1.0 if gap <= 0 else 0.55 if gap == 1 else 0.15 if gap == 2 else 0.10
    # Years rule: how many years short of the job's minimum the candidate is.
    years = 1.0
    if job_min_years is not None and job_min_years >= 0 and cand_years is not None:
        # One year of stretch: a 1-year candidate fits a 2-year minimum.
        gap = job_min_years - (cand_years + 1)
        years = years_step(gap)
    return min(level, years)


def _sigmoid(logit):
    """Squash any score into 0-1."""
    # tanh form: no overflow for large negative logits.
    return 0.5 * (1 + math.tanh(logit / 2))


def funnel(candidates, profile_text, cand_level, cand_years,
           use_rerank=True, pool_size=100, top_k=15, seniority=True,
           years_rule="skill_score", profile=None, dismissal_feedback=None):
    """candidates: dicts with doc (focused text as page_content), retrieval_rank and
    retrieval_score, in Retrieval order. pool_size/top_k 0 = all. profile (a resume dict) is
    needed for the skill rules. Jobs like ones in dismissal_feedback sort after the rest, as
    retrieval's stable partition did. Returns (rows, reranked)."""
    from backend.search.matching.preferences import dismissal_matcher

    dismissed = dismissal_matcher(dismissal_feedback)
    # Matched under every rule so each row can show its skills.
    have = candidate_skill_years(profile)
    # 1. Deduplicate.
    rows, seen = [], set()
    for item in candidates:
        key = posting_key(item["doc"].metadata)
        if key in seen:
            continue
        seen.add(key)
        # Work out each job's multipliers once: level, overall years, and (depending on
        # years_rule) per-skill years as a penalty or as a score adjustment.
        meta = item["doc"].metadata
        matches = skill_matches(json.loads(meta.get("skill_years") or "{}"), have)
        level = seniority_multiplier(meta.get("seniority_level"), None, cand_level, cand_years)
        overall = seniority_multiplier(None, meta.get("min_years_exp"), None, cand_years)
        penalty = skill_penalty(matches)
        years = overall if years_rule == "skill_score" or penalty is None else min(overall, penalty)
        rows.append(dict(
            item,
            level_multiplier=level,
            years_multiplier=years,
            seniority_multiplier=min(level, years) if seniority else 1.0,
            skill_matches=matches,
            skill_adjustment=skill_adjustment(matches) if years_rule == "skill_score" else 0.0,
            dismissed=dismissed(meta),
        ))
    # 2. Seniority-adjusted RRF, re-sorted (stable, so ties keep Retrieval order).
    rows.sort(key=lambda row: (row["dismissed"], -row["retrieval_score"] * row["seniority_multiplier"]))
    # 3. Rerank pool cap.
    pool = rows[:pool_size] if pool_size else rows
    # 4. Cross-encoder score normalized to [0, 1]; else min-max of the raw RRF scores, so the
    # seniority multiplier is applied once, in step 5.
    reranked = False
    if pool and use_rerank:
        try:
            logits = rerank.scores(profile_text, [row["doc"].page_content for row in pool])
            for row, logit in zip(pool, logits):
                row["rerank_score"] = _sigmoid(logit)
            reranked = True
        except Exception as exc:
            print(f"Cross-encoder rerank skipped; using normalized retrieval scores: {type(exc).__name__}")
    else:
        print("Cross-encoder rerank off; using normalized retrieval scores.")
    if not reranked:
        values = [row["retrieval_score"] for row in pool]
        low, high = min(values, default=0.0), max(values, default=0.0)
        for row in pool:
            row["rerank_score"] = (row["retrieval_score"] - low) / (high - low) if high > low else 1.0
    # 5. Final score, sort, shortlist cut.
    for row in pool:
        row["final_score"] = row["rerank_score"] * row["seniority_multiplier"] + row["skill_adjustment"]
    pool.sort(key=lambda row: (row["dismissed"], -row["final_score"]))
    shortlist = pool[:top_k] if top_k else pool
    # 6. Hydrate the full posting, for the shortlist only.
    for row in shortlist:
        row["doc"] = copy.deepcopy(row["doc"])
        full = posting_text(row["doc"].metadata)
        if full:
            row["doc"].page_content = full
    return shortlist, reranked
