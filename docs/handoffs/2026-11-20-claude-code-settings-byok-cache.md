# Settings: BYOK board keys, cache menu, 100 collection batches

- Tool / model: Claude Code, claude-opus-5-5. Branch: `improve-seniority-matching` (uncommitted).
- Objective: collect more jobs per search; manage job-board keys and local caches from Settings.

## Changed

- `backend/search/adaptive.py`: `JOB_COLLECTION_MAX_BATCHES` default 12 → 100, then 30 (ceiling stays 100);
  `.env.example`, Architecture, DEVELOPMENT, PRD, DECISIONS updated.
- `backend/api_keys.py`, `backend/routers/api_keys.py`, `backend/schemas/contracts.py`: providers
  `serpapi` (checked via free `account.json`) and `adzuna` (app ID + key, checked via the
  categories endpoint, one quota call). `ApiKeyInput.app_id`, `ApiKeyStatus.needs_app_id`.
  Adzuna is stored as `[app_id, key]`; older string entries still load.
- New `backend/cache.py`, `backend/routers/cache.py`: `GET /api/settings/cache`,
  `DELETE /api/settings/cache[/{name}]`; 409 while any worker is active. Clearing `job_index`
  also drops `shared_index._CORPORA` and Chroma's client cache.
- `frontend/src/views/SettingsView.vue`: "Bring your own keys" and "Cache" sections; mocks and
  generated types updated. README documents both.

- Later the same day: `backend/search/adaptive.py` reads LinkedIn descriptions in a background
  thread (`background=("linkedin",)`); `collection.card_duplicate` skips a LinkedIn fetch when
  another board already kept the same company/title/city. Tests in `test_adaptive_collection.py`;
  `test_jobspy_details` now allows up to 4 LinkedIn card pages before a description 429 blocks.
  Evaluation manager should review the merge rule; speed gain not measured live.

## Checks

- `./scripts/check.sh`: 383 Python tests OK, 91 frontend tests OK, build OK. No `--e2e`, no live
  provider calls (SerpApi/Adzuna verification URLs are untested against the real services).

## Open

- Clearing races with a worker that starts at the same instant (not all starts take `RUNS_LOCK`).
- 100 batches with no time limit can make searches long and spend paid SerpApi/Adzuna calls.
- Next: project manager review of scope; browser check of the Settings page.
