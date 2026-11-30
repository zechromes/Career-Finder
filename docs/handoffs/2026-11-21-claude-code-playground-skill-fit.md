# Playground skill fit

- Tool / model: Claude Code, claude-opus-5-5. Branch: `improve-seniority-matching` (uncommitted).
- Objective: in `/eval` Ingestion, score each extracted posting's per-skill and overall
  years against the uploaded profile, ranked. Playground only; real searches unchanged.

## Changed

- `backend/search/skill_fit.py` (new): `skill_years(profile)` from `entry_evidence`
  (month sets, so overlaps count once; job/internship full, other entries half;
  tech_skills-only = "claimed"), `fit(table, years, posting)` with explainable rows.
- `backend/routers/playground.py`: `POST /api/playground/skill-fit` (no model call).
- `backend/schemas/playground.py`: `SkillFitRequest`, `SkillYears`, `FitRow`,
  `SkillFitResult`, `SkillFitPlayground`. Regenerated `openapi.json` / `api.d.ts`.
- `frontend/src/views/EvalView.vue`: "Score skill fit" button, ranking table, per-job rows.
- `tests/test_skill_fit.py` (new), `docs/Architecture.md`.

## Decisions

Per-skill uses effective years (project time at half weight); overall uses professional
`years_of_experience` only. Gap scores 1.0 / 0.7 / 0.3 / 0 at ≤0 / ≤1 / ≤2 / >2 years;
required weight 1, preferred 0.5; above `years_max` + 1 caps at 0.8; domain-only year
requirements are not measured; multiplier `(0.5 + 0.5·skill) × (0.5 + 0.5·overall)`.
Skill names use `posting_metadata._skill_id` on both sides (no alias table yet).

## Checks

`./scripts/check.sh` passed (416 Python tests, 93 frontend tests, build). No e2e or MSW
mock: the metadata panel has none either. No live run; fit quality is unmeasured.

## Open

- Thresholds untuned; compare against labels before using the multiplier in real ranking.
- Without an alias table, `reactjs` vs `react` style mismatches score as missing skills.
- Restart the backend to serve the new route.

## Follow-up: Role ads query family (code-built)

- `backend/search/ranking.py`: `role_ads` in `QUERY_FAMILIES`; per target role a
  `Job ad: Title: <level> <role>\nRequirements: <skills>` query (dense only) and a
  `<title> <skills>` keyword line; up to 8 entry-backed skills, resume order on ties;
  level word from `career_level` unless the role already has one (a typed "Senior" stays).
  Shares the roles vote. Playground families only; real searches unchanged.
- `backend/routers/playground.py`: the HyDE-failure check ignores role ads.
- `backend/schemas/playground.py`, `EvalView.vue` ("Role ads (code)" checkbox), test in
  `tests/test_playground.py`. `./scripts/check.sh` passed (417 Python, 93 frontend, build).
- Open: same skills for every role; recall vs HyDE not compared on labels yet.

## Follow-up 2: Role ads rebuilt (replaces the follow-up above)

- `backend/search/role_ads.py` (new) replaces the inline block in `ranking.py`. Per role:
  `Job ad: Title / Summary / Responsibilities / Requirements` (dense only, ≤ 900 chars) and a
  keyword line with every entry-backed skill. Skills from `tech_skills` only; `IMPLIED` map
  (PyTorch ⇒ Python, Vue ⇒ JavaScript); duties are entry summaries; ranking per role is
  0.7 × scaled embedding similarity + 0.3 × scaled evidence; claimed-only skills with
  similarity ≥ 0.5 (scaled) become "(preferred)", max 4.
- Embeddings: `text-embedding-3-small`; skill names and roles via `CachedJobEmbeddings`,
  entry summaries uncached. Failure → `RoleAdsError` → playground 502.
- Tests: `tests/test_playground.py` (fake vectors). `./scripts/check.sh` passed (418 Python,
  93 frontend, build). No live embedding call made; output on a real resume unseen.

## Follow-up 3: general duties, role-only summary, caches cleared

- Responsibilities = `skill_groups[].query` sentences ranked per role (0.7 similarity + 0.3
  mean evidence of the group's skills); entry summaries only when there are no groups.
  Summary = "We are looking for a <title> to join our team." (no tools).
- All Settings caches cleared via `DELETE /api/settings/cache` at the user's request.
- `./scripts/check.sh` passed (418 Python, 93 frontend, build).
