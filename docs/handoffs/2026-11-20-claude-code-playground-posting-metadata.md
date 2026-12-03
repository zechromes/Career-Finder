# Playground posting metadata

- Tool / model: Claude Code, claude-opus-5-5. Branch: `improve-seniority-matching` (uncommitted).
- Objective: in `/eval`, prefill Ingestion target roles from Upload's suggested roles, and
  add an "Extract metadata" step that turns each kept job into the structured record in
  `docs/Job_ingestion_extract.md`. Playground only (user's choice); real searches unchanged.

## Changed

- `backend/search/posting_metadata.py` (new): schema, prompt, post-validation, disk cache.
- `backend/routers/playground.py`: `POST /api/playground/job-metadata` (8 parallel calls).
- `backend/schemas/playground.py`: `MetadataRequest`, `JobMetadataResult`, `MetadataPlayground`.
- `backend/paths.py`, `backend/cache.py`, `backend/routers/cache.py`: `.cache/job_metadata/`,
  clearable from Settings.
- `frontend/src/views/EvalView.vue`: roles prefill, Extract metadata form, per-job panel.
- Regenerated `frontend/openapi.json`, `frontend/src/types/api.d.ts`.
- `tests/test_posting_metadata.py` (new), `docs/Architecture.md`, `docs/DECISIONS.md`.

## Decisions (user)

Playground only; free snake_case skill IDs (no vocabulary); separate button; default
model `gpt-4o-mini`. Code owns id, posted_at, closes_at (UTC via `JOB_DEFAULT_TIMEZONE`),
content_hash, ingested_at, bm25 SKILLS line, seniority.years_min; non-verbatim quotes cleared.

## Checks

`./scripts/check.sh` passed (403 Python tests, frontend tests, build). No live model call
was made; extraction quality on real postings is unmeasured.

## Follow-up: hard collection time limit

`backend/search/adaptive.py`: `JOB_COLLECTION_MAX_SECONDS` (default 300) stops searching,
checkpoint/background description reads and retry waits; unread cards are dropped as
`budget` / "time limit reached". Applies to real searches and the playground. Tests in
`tests/test_adaptive_collection.py`; docs and `.env.example` updated. Check passed (406 tests).

## Open

- Running backend (no `--reload`) must be restarted to serve the new route.
- Spec seniority labels (10) are not mapped to profile career levels (5).
- Using `embed_text` in real retrieval needs a labeled before/after comparison
  (evaluation manager).
