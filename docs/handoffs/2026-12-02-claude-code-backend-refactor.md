# Backend refactor, steps 1–4 (behaviour-preserving)

- Tool / model: Claude Code, Opus 5.5
- Branch: `refactor-backend-structure` (from `improve-seniority-matching`; that
  branch's uncommitted frontend/docs edits were carried over untouched)
- Roles: project manager (scope, docs), backend engineer, test engineer

## Objective

Improve backend readability and structure without changing behaviour, public
APIs, response formats, or env/config names; no new dependencies.

## Changed paths

- `backend/search/postings.py` (new): field parsing, age/location filters, URL
  identity, deduplication, moved verbatim from `collection.py`.
- `backend/search/adzuna.py` (new): Adzuna country map and API client, moved
  verbatim from `collection.py`.
- `backend/search/collection.py`: re-imports every moved name, so existing
  `from backend.search.collection import …` and `patch.object(collection, …)` work.
  1,495 → 1,037 lines.
- `backend/search/retrieval.py`: duplicate `_location_matches` wrapper replaced
  by an import of the one in `postings`.
- `backend/search/service.py`: `execute_job_search` 625 → 414 lines; extracted
  `_drop_ineligible`, `_finish_without_new_jobs`, `_write_jobs_csv`, `_shortlist`,
  `_publish_results`. Evaluation closures that share mutable state stay inline.
- `backend/profiles/storage.py`, `backend/routers/__init__.py`: removed the
  domain → HTTP-layer import; the profiles router is registered in the same loop
  as the others, at the same position.
- Tests: new `tests/test_search_pipeline_filters.py`, `tests/test_collection_helpers.py`
  (characterization). `urlopen` patch targets in `test_worldwide_search.py` and
  `test_adzuna_board.py` now point at `backend.search.adzuna`.
- GPT evaluator default is `gpt-6.1-terra` (code already did this; test,
  `.env.example`, `docs/DEVELOPMENT.md`, `docs/Architecture.md` aligned; dated
  entry in `docs/DECISIONS.md`).

## Checks

- Backend unit suite after every step: 474 tests, all pass (baseline was 456
  with one failure, the GPT default mismatch, now resolved).
- OpenAPI schema and route list compared with a pre-refactor snapshot after
  every step: identical. Path/method registration order matches `frontend/openapi.json`.
- Not run: frontend tests, build, e2e (`./scripts/check.sh`); no frontend code changed.

## Unresolved / next

- Step 5 (optional): split `_fetch_job_vacancies_uncached` (adaptive vs CLI
  path). Add tests for the adaptive `cards()` branches first.
- `eligible` (pipeline) vs `filters.filter_reason` differ for padded exclusion
  terms; merging is a behaviour change and needs an owner decision.
- Two different functions are named `evaluate_jobs` (orchestration vs providers).
- Nothing committed yet.
