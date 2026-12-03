# Group backend/search into subpackages (behaviour-preserving)

- Tool / model: Claude Code, Opus 5.5
- Branch: `refactor-backend-structure`
- Roles: project structure maintainer (`agents/skills/structure-tidier/SKILL.md`)

## Objective

Make `backend/search/` easier to navigate by grouping its modules by pipeline
stage. No behaviour, API, or config changes.

## Old → new paths

| Package | Modules |
| --- | --- |
| `backend/search/` (unchanged) | `service.py` |
| `backend/search/ingestion/` | `collection`, `adaptive`, `postings`, `collection_cache`, `ingestion_log`, `history`, `board_cooldown`, `locations` |
| `backend/search/ingestion/boards/` | `adzuna`, `seek`, `google_jobs`, `jobspy_details`, `linkedin_details` |
| `backend/search/queries/` | `query_architect`, `hyde` |
| `backend/search/matching/` | `retrieval`, `ranking`, `rerank`, `shared_index`, `embedding_cache`, `embedding_text`, `metadata_filter`, `post_retrieval`, `filters`, `preferences`, `skill_years` |

## Decisions

- Moved with `git mv`; every import and `mock.patch` target was updated in
  place. No compatibility shims at old paths, because patching a shim does not
  patch the real module and the tests would silently stop checking anything.
- `locations` sits in `ingestion/` although matching also uses it.
- Historical notes (`docs/handoffs/`, `docs/archive/`, `docs/superpowers/`)
  keep their old paths on purpose. Current docs, `.env.example`, scripts and
  tests were updated.
- Logger names follow module paths (for example
  `backend.search.ingestion.collection`).

## Checks

- Backend unit suite: 473 tests pass before and after.
- OpenAPI schema: byte-identical before and after.
- Every `backend.search` import line in the repo (132 distinct) executed successfully.
- `./scripts/check.sh`: backend stage passes. The frontend `npm test` stage fails
  in `tests/json-block.spec.ts` (no active Pinia for `JsonBlock.vue`). No
  frontend files changed in this move, so the failure predates it. The build and
  legacy test stages did not run because of that failure.

## Unresolved / next

- Frontend: fix the `json-block.spec.ts` Pinia setup (frontend/test engineer).
- Restart the app after pulling: backend module paths changed.
