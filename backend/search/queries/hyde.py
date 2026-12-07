"""Hypothetical job ads (HyDE) for the role queries of QUERY_BUILDER=hyde.

Ads are written in posting language from resume evidence only, cached on disk by their
inputs, and searched densely; any failure falls back to the plain role titles.
"""

import hashlib
import json
import re
import time

from pydantic import BaseModel, Field

from backend.paths import HYDE_QUERY_CACHE_DIR

# Marks a query as a generated ad; retrieval sends it to dense search only.
HYDE_PREFIX = "Job ad: "
# Bump when the prompt changes so cached ads are regenerated.
PROMPT_VERSION = "hyde-v2"
# Seconds a failed prompt is not retried, so one search doesn't pay for the same failure twice.
_FAILURE_TTL = 300
# Cache key of a failed prompt -> time.monotonic() when it failed.
_FAILED = {}

# Default style ("profile"): ads modelled on the candidate's own recent work entries.
PROMPT = """Write {count} job postings this candidate would be a strong match for,
as they appear on SEEK or LinkedIn once the company intro and benefits are removed.

Make them different: each posting targets a different one of the target roles; if there
are fewer roles than postings, vary the industry instead.

Format each posting exactly like this:
### <job title>
<1-2 sentences on what the team builds>
Responsibilities:
- <3-4 bullets>
Requirements:
- <4-6 bullets, including years of experience>

Rules:
- Seniority: {level}. {years_rule}
- Build the requirements mainly from the candidate's skills below. You may add up to
  two requirements that postings for this role commonly ask for, but nothing specialist
  from another field.
- Write in the wording employers use in postings, not resume wording.
- No company names, salary, benefits or culture statements.

Target roles: {roles}
Strongest skills: {skills}
Most recent work:
{experience}"""

# Ads of the kind employers post: no candidate work is given, so no project is described.
# Experiment, off by default: enable with RETRIEVAL_WEIGHTS {"hyde_style": "market"} (see DECISIONS.md, 20 Nov).
MARKET_PROMPT = """Write {count} short, different job ads of the kind employers commonly post for
the target roles below, at this candidate's level, that the candidate would match.
Each ad: a common job title, then 3-4 sentences of typical responsibilities and requirements.

Rules:
- Describe the role as an employer advertises it; never a specific product or project.
- Name only skills, tools and domains from the list below; add none.
- Seniority level: {level}. {years_rule}
- No company names, salary, benefits or culture statements.

Target roles: {roles}
Strongest skills: {skills}"""


# Structured-output schema for the LLM reply: one to three ad texts.
class _Ads(BaseModel):
    ads: list[str] = Field(min_length=1, max_length=3)


def _years_rule(years):
    """Prompt line capping the experience an ad may ask for at the candidate's own years."""
    if years is None:
        return "Do not state a number of years of experience."
    return f"Do not ask for more than {years:g} years of experience."


def _asks_more_years(ad, years):
    """True when the ad names a year count ("3+ years", "5 yrs") above the candidate's, or any when years is unknown."""
    asked = [int(value) for value in re.findall(r"(\d{1,2})\s*\+?\s*(?:years?|yrs)\b", ad, re.I)]
    return bool(asked) and (years is None or max(asked) > years)


def _generate(prompt):
    """One LLM call on the profile model; separate so tests can patch it."""
    from backend.models import profile_llm, profile_model_id

    return profile_llm(profile_model_id("openai")).with_structured_output(_Ads).invoke(prompt).ads


def job_ads(roles, skills, experience, years=None, level="unknown", count=3, style="profile"):
    """Up to `count` ads, or [] when generation fails or the profile names nothing to search.

    style="market" leaves the candidate's work out, so ads read like common postings."""
    if not (roles or skills):
        return []
    # Fill the chosen prompt; blanks get a neutral wording instead of an empty line.
    # The cache key hashes the full prompt, so each style caches separately.
    prompt = (MARKET_PROMPT if style == "market" else PROMPT).format(
        count=count,
        level=level if level and level != "unknown" else "match the work below",
        years_rule=_years_rule(years),
        roles=", ".join(roles) or "any that fit the skills",
        skills=", ".join(skills) or "none listed",
        experience="\n".join(f"- {entry}" for entry in experience) or "- none listed",
    )
    key = hashlib.sha256(f"{PROMPT_VERSION}\n{prompt}".encode()).hexdigest()
    path = HYDE_QUERY_CACHE_DIR / f"{key}.json"
    # Same profile and prompt: reuse the ads from disk, no LLM call.
    if path.exists():
        return json.loads(path.read_text(encoding="utf-8"))
    # A search builds queries and weights in two calls; both must see the same failure.
    # shortcut: a failure is remembered per process for 5 minutes, move to a request-scoped memo if that bites.
    if time.monotonic() - _FAILED.get(key, -_FAILURE_TTL) < _FAILURE_TTL:
        return []
    # Ask the model; on any error remember the failure and fall back to role titles.
    try:
        ads = [str(ad).strip() for ad in _generate(prompt)][:count]
    except Exception as error:
        print(f"HyDE generation failed; using role titles instead: {type(error).__name__}")
        _FAILED[key] = time.monotonic()
        return []
    # The prompt forbids inflated experience; drop any ad that ignored it.
    ads = [ad for ad in ads if ad and not _asks_more_years(ad, years)]
    if not ads:
        _FAILED[key] = time.monotonic()
        return []
    # Save the usable ads for next time.
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(ads, ensure_ascii=False), encoding="utf-8")
    return ads
