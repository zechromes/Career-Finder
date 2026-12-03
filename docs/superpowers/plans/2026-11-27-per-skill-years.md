# Per-skill years in Post-Retrieval Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A Playground "Years rule" (`skill_score` default, `skill_penalty`, `overall`) that compares years per skill.

**Architecture:** One new rules-only module, `backend/search/skill_years.py`, holds the posting
extractor, the resume per-skill years and the two per-skill rules. `vector_record` stores the
posting side as a JSON string (Chroma metadata must be scalar). `post_retrieval.funnel` picks
the rule; the router and Vue panel expose it.

**Tech Stack:** Python `re`/`json`, FastAPI + Pydantic, Vue 3, openapi-typescript.

**Spec:** `docs/superpowers/specs/2026-11-27-per-skill-years-design.md`

## Global Constraints

- No hard-coded skill or alias lists; only generic grammar words (articles, "role", "industry").
- A regex miss is unknown, never a gap. Years capped at 20.
- `funnel` keeps `years_rule="overall"` as its Python default so existing callers are unchanged;
  the Playground request defaults to `"skill_score"`.
- Score constants from the spec: adjustment `0.2 × (skill_score − 0.5)`; coverage dated
  `max(0.25, min(1, c/required))`, undated 0.25, listed only 0.1, none 0; penalty `c` = 0.5 for
  undated or listed only.

## Review Focus

- Phrases like "5 years in a similar role" or "in the industry": must not become a skill (else every job is penalized).
- A posting stating only overall years ("5+ years of experience."): no skill years; penalty falls back to the overall rule.
- "present" end dates and overlapping entries for one skill: counted once, up to today.
- Education entries with dates: undated evidence only.
- Old saved profiles without `entry_evidence`: listed-only or none, no crash.

---

### Task 1: Skill-years rules module

**Files:** Create `backend/search/skill_years.py`; Test `tests/test_skill_years.py`

**Produces:**
- `posting_skill_years(text: str) -> dict[str, int]`: normalized phrase -> required years (max when repeated).
- `candidate_skill_years(profile: dict, today: date | None = None) -> dict[str, tuple[str, float | None]]`: normalized skill -> (`"dated"|"undated"|"listed"`, years or None).
- `skill_matches(required: dict[str, int], candidate: dict) -> list[dict]`: one `{skill, required, kind, years}` per required phrase; `kind` `"none"` when unmatched. Best match: dated with most years, then undated, then listed.
- `skill_penalty(matches) -> float | None` (None when no matches; lowest step across skills).
- `skill_adjustment(matches) -> float` (0.0 when no matches).
- `years_step(gap) -> float`: today's years table, moved from `seniority_multiplier` and reused by it.

Tests (synthetic): "5+ years of experience in aged care" -> `{"aged care": 5}`; "3 years' experience with React and Node.js" -> react 3, node js 3; "Forklift operation: 2+ years" -> forklift operation 2; "5 years in a similar role" and "5+ years of experience." -> `{}`; overlap of two dated jobs with one skill counted once; "present" end; dated education -> undated; listed-only; "react js" matches resume "React"; penalty and adjustment values from the spec's examples (Python 3 of 4 + SQL 1 of 2 -> adjustment 0.025; none -> -0.1; full -> 0.1).

- [ ] Write tests, run `python3 -m pytest tests/test_skill_years.py` -> FAIL
- [ ] Implement, run again -> PASS

### Task 2: Index and funnel

**Files:** Modify `backend/search/collection.py` (`vector_record`), `backend/search/post_retrieval.py`; Test `tests/test_post_retrieval.py`, `tests/test_embedding_text.py`

- `vector_record` metadata gains `"skill_years": json.dumps(posting_skill_years(description))`.
- `funnel(..., years_rule="overall", profile=None)`: `overall` as today; `skill_penalty` uses `min(level, skill_penalty or overall years)`; `skill_score` uses level only and `final = rerank × seniority + skill_adjustment`. Rows gain `skill_matches` and `skill_adjustment`.
- Tests: skill_score lifts a job whose skills you meet above an equal-rerank job you miss; skill_penalty falls back to overall when a job has no skill years.

### Task 3: Playground API and UI

**Files:** `backend/schemas/playground.py`, `backend/routers/playground.py`, `frontend/src/views/EvalView.vue`, `frontend/src/components/RankedJobs.vue`, `frontend/src/mocks/playground.ts`, regenerated `frontend/openapi.json` + `frontend/src/types/api.d.ts`, `docs/Architecture.md`.

- Request `years_rule: Literal["skill_score", "skill_penalty", "overall"] = "skill_score"`. `PostRankedJob` gains `skill_matches: list[SkillMatch]`, `skill_adjustment: float`; response gains `skill_years_jobs: int`.
- Panel select "Years rule"; summary "skill years found in N of M jobs"; job line shows `+ skill 0.025` and `python 4y (you 3y)`.
- Endpoint test asserts the new fields; `vue-tsc --noEmit` passes; `./scripts/check.sh`.
