# Playground ingestion progress

- Tool / model: Claude Code, Opus 5.5. Branch: `improve-seniority-matching` (uncommitted).
- Objective: show live progress while the playground's Ingestion stage collects, since
  a live run ("AI Engineer", Australia, LinkedIn + SEEK: 182 jobs in 185 s) showed
  nothing until the response and looked empty.

## Changed

- `GET /api/playground/ingestion/progress` (`IngestionProgress`: running, status, jobs),
  fed by the ingestion's `on_status` / `on_progress`; one process-wide record
  (`shortcut:` comment in `backend/routers/playground.py`).
- `frontend/src/views/EvalView.vue` polls it each second: indeterminate bar, live status,
  kept count, elapsed seconds. `.progress-indeterminate` moved from
  `ApplicationStepper.vue` to `style.css`. OpenAPI and `api.d.ts` regenerated; mock and
  e2e updated; endpoint listed in `docs/Architecture.md`.
- Parallel board collection was tried in this session and reverted at the user's
  request; `adaptive.py`, `ingestion_log.py`, their tests and docs are as before.

## Follow-up: filtering before description fetch

- Cross-board duplicate check moved into `adaptive.enrich`, so every board's description
  fetch (rounds, checkpoint, background, retries) skips a card already kept from another
  board; cards with inline text are left to the merge. Tests added in
  `tests/test_adaptive_collection.py`; Python suite 436 OK.
- Title-based seniority exclusion under Automatic: replayed `title_exceeds_candidate_level`
  on the labeled pilot pools; it would drop 15/27 strong matches. Not enabled pending
  the user's decision (evaluation-manager concern). Recorded in `docs/DECISIONS.md`.

## Checks

See the final report of this session; frontend `tests/json-block.spec.ts` fails
independently (no active Pinia in untracked `JsonBlock.vue`).

## Open

- Collection is still sequential across boards; a slow or rate-limited board holds up
  the others.
