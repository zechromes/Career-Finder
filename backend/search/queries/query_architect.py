"""Playground: one model call turns a parsed profile into market-aligned hybrid-search queries.

Works for any industry. HyDE ads are searched densely, skill groups densely and by BM25,
keyword queries by BM25 only. Each family gets a third of the weight, split evenly (untuned).
Counts, the 5-term cap and the years limit are enforced here too, since a model can ignore
them; evidence backing is left to the prompt, because literal word matching would drop
foundational skills it asks for (Python beside PyTorch, financial modeling beside DCF work).
"""

import hashlib
import json

from pydantic import BaseModel, Field

from backend.paths import HYDE_QUERY_CACHE_DIR
from backend.search.queries.hyde import HYDE_PREFIX

# Marks a query retrieval sends to BM25 only, with the prefix removed.
KEYWORDS_PREFIX = "Keywords: "
# Bump when the prompt changes so cached results are regenerated.
PROMPT_VERSION = "architect-v3"

SYSTEM = """You are a search query architect for a job-matching RAG pipeline.
Your job is to convert any candidate's parsed profile—across any industry or profession—into focused, market-aligned search queries for Hybrid Search (Dense Vector + BM25).

Follow these rules strictly:

1. MARKET-STYLE HYDE ADS (2 to 3 ads)
- Select the top 2 to 3 distinct career tracks from `preferred_domains` (e.g., two different target job titles that realistically fit the candidate).
- Generate exactly ONE short, realistic job posting per track so no single niche or past project dominates.
- Write each ad in the voice of a real employer hiring for the candidate's exact `career_level` and `relevant_years_experience`.
- Phrase seniority the way real job postings do (e.g., "Graduate", "Junior", "Entry-level", "0–2 years of experience", "Mid-level", "Senior")—never write unnatural phrasing like "0 years of commercial experience".
- Use broadly adopted industry terminology and standard role responsibilities rather than hyper-specific project combinations or niche internal workflows.
- Do NOT describe the candidate's personal projects, hackathons, or academic theses.
- Keep each ad concise (3–4 sentences, ~50–70 words).

2. CAPPED SKILL GROUPS (3 to 4 groups)
- Group the candidate's strongest professional skills into 3 to 4 distinct domain clusters.
- Cap each group at a MAXIMUM of 5 high-signal, market-standard terms.
- Always include foundational, high-demand core skills, tools, or certifications for the candidate's field (e.g., Excel or financial modeling for finance, Python or SQL for tech/data, Salesforce or CRM for sales, Figma for design)—do not assume they are implied by narrower tools.
- Require evidence backing: only include skills supported by `entry_evidence` (jobs, internships, or projects). Drop isolated, unbacked skills listed once with no supporting evidence.
- Drop generic or low-signal groups that rarely define a job posting on their own (e.g., "Other skills", "General office tools", "Soft skills", "Basic practices").

3. ROLE-ALIGNED KEYWORD STACKS (2 to 3 queries)
- Generate 2 to 3 flat keyword strings optimized for BM25 exact matching.
- Each string must represent ONE coherent role track and contain 5 to 6 co-occurring, widely searched industry terms (mixing core domain skills with primary tools/platforms).
- Never mix unrelated tracks in the same string (e.g., do not combine unrelated specializations that rarely appear together in a single job ad).
- NEVER hyphenate multi-word phrases—always use spaces (e.g., write "computer vision" and "deep learning", NOT "computer-vision" or "deep-learning"). Only keep a hyphen if it is part of a literal brand or standard term (e.g., "scikit-learn", "e-commerce").

Output valid JSON only, matching the required schema. Do not include markdown fences or commentary.

Return JSON in this exact format:
{
  "hyde_ads": [
    {
      "track": "string (distinct target job title)",
      "query": "string (3-4 sentence market-style job ad)"
    }
  ],
  "skill_groups": [
    {
      "name": "string (domain cluster name)",
      "skills": ["skill1", "skill2", "skill3", "skill4", "skill5"]
    }
  ],
  "keyword_queries": [
    "string (5-6 co-occurring keywords for one role track)"
  ]
}"""


# The reply's shape; the model must return exactly these fields.


class HydeAd(BaseModel):
    track: str = Field(description="Distinct target job title.")
    query: str = Field(description="3-4 sentence market-style job ad.")


class SkillCluster(BaseModel):
    name: str = Field(description="Domain cluster name.")
    skills: list[str] = Field(description="At most 5 high-signal, market-standard terms.")


class QueryPlan(BaseModel):
    hyde_ads: list[HydeAd] = Field(description="2 to 3 ads, one per distinct track.")
    skill_groups: list[SkillCluster] = Field(description="3 to 4 capped skill groups.")
    keyword_queries: list[str] = Field(description="2 to 3 strings of 5-6 co-occurring keywords.")


class ArchitectError(RuntimeError):
    """The model call failed; callers fall back to another query builder."""

    pass


def _profile_input(profile, roles):
    """Only what the rules use; the resume text, name and contact details stay out."""
    return json.dumps(
        dict(
            preferred_domains=list(roles) or profile.get("preferred_domains") or [],
            career_level=profile.get("career_level") or "unknown",
            relevant_years_experience=profile.get("years_of_experience"),
            tech_skills=profile.get("tech_skills") or [],
            entry_evidence=[
                {key: entry.get(key) for key in ("type", "start", "end", "summary", "hard_skills")}
                for entry in profile.get("entry_evidence") or []
            ],
        ),
        ensure_ascii=False,
    )


def _generate(text):
    """One model call for the plan; separate so tests can replace it."""
    from backend.models import profile_model_id
    from backend.profiles.extraction import structured_output

    return structured_output(profile_model_id("openai"), QueryPlan, SYSTEM, text)


def plan(profile, roles=()):
    """The model's plan with counts, the term cap and the years limit enforced; cached."""
    # Same profile and prompt as before: reuse the saved plan, no model call.
    text = _profile_input(profile, roles)
    key = hashlib.sha256(f"{PROMPT_VERSION}\n{SYSTEM}\n{text}".encode()).hexdigest()
    path = HYDE_QUERY_CACHE_DIR / f"architect-{key}.json"
    if path.exists():
        return QueryPlan.model_validate_json(path.read_text(encoding="utf-8"))
    try:
        result = _generate(text)
    except Exception as error:
        raise ArchitectError(type(error).__name__) from None
    from backend.evaluation.candidate_fit import stated_experience_years

    # The posting rule: a range counts by its minimum, so "0–2 years" fits a graduate.
    years = profile.get("years_of_experience") or 0
    # Enforce the rules in code: up to 4 groups of up to 5 unique terms, up to 3 ads
    # that ask for no more years than the candidate has, and up to 3 keyword lines.
    groups = [
        SkillCluster(name=group.name, skills=terms)
        for group in result.skill_groups
        if (terms := [s.strip() for s in dict.fromkeys(group.skills) if s.strip()][:5])
    ]
    result = QueryPlan(
        hyde_ads=[
            ad for ad in result.hyde_ads
            if (stated_experience_years(ad.query) or 0) <= years
        ][:3],
        skill_groups=groups[:4],
        keyword_queries=[line.strip() for line in result.keyword_queries if line.strip()][:3],
    )
    # Save the cleaned plan for next time.
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(result.model_dump_json(), encoding="utf-8")
    return result


def weighted_queries(result):
    """Query text -> weight; each non-empty family a third, split evenly; sums to 1."""
    families = [
        [f"{HYDE_PREFIX}{ad.query}" for ad in result.hyde_ads],
        [f"{group.name}: {', '.join(group.skills)}" for group in result.skill_groups],
        [f"{KEYWORDS_PREFIX}{line}" for line in result.keyword_queries],
    ]
    # An empty family gives its share to the others.
    families = [family for family in families if family]
    weights = {}
    for family in families:
        for query in family:
            weights[query] = weights.get(query, 0) + 1 / len(families) / len(family)
    return weights
