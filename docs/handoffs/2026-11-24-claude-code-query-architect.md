# Query architect replaces playground query families

- Tool / model: Claude Code, claude-opus-5-5. Branch: improve-seniority-matching.
- Objective: one model call turns the parsed profile into HyDE ads, capped skill groups and
  keyword stacks for the playground's hybrid search, replacing the families selector,
  query experiments and role ads. Real searches unchanged.

## Changed
- New `backend/search/query_architect.py`: user's prompt verbatim as system prompt; limits
  re-enforced in code (5 de-duplicated evidence-backed terms per group, <=3 ads without
  inflated years, <=4 groups, <=3 stacks); cached in the HyDE cache dir; thirds weighting.
- `retrieval.py`: `Keywords: ` queries are BM25 only (prefix stripped).
- Removed: `backend/search/role_ads.py` (was untracked; copy kept in the session scratchpad),
  `family_query_weights`, `QUERY_FAMILIES`, `families`/`options` hooks in `_evidence_votes`,
  `retrieval_weights(extra)`, `QueryOptions`, `QueryRequest.families/options`.
- Kept: `RETRIEVAL_WEIGHTS` keys `skill_group_size`, `catch_all_skills`, `hyde_style` (real
  searches can still set them); their tests now go through `RETRIEVAL_WEIGHTS`.
- UI: Pre-Retrieval B has one Generate button and a "Searched as" column.

## v2 prompt (industry-agnostic)
- Schema now `hyde_ads[{track, query}]`, `skill_groups`, `keyword_queries`; PROMPT_VERSION
  architect-v2. Code evidence filter removed (it dropped foundational skills the prompt asks
  for). Ad years check now uses `stated_experience_years` (range minimum), so "0–2 years"
  graduate ads are kept.

## Checks
- `./scripts/check.sh --e2e`: passed (429 Python, 94 frontend, build, 36 e2e).

## Open
- No live model run; prompt adherence unverified. No labelled recall comparison against
  the old families (evaluation manager). Family thirds are untuned.
