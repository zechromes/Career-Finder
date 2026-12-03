# Playground latency, collected posts, description retry

- Tool/model: Claude Code, claude-opus-5-5. Branch: improve-seniority-matching (uncommitted).
- Objective: in the playground, show collected job posts and raw API output, add latency
  per stage step, and stop dropping jobs as "no description" when they were never read.

## Changed
- `backend/observability.py`: `timings()` context records wall time per named span
  (every `@stage`, collection batch/step, model request) without LangSmith.
- `backend/routers/playground.py`, `backend/schemas/playground.py`: each stage returns
  `latency {total_seconds, phases[name, calls, seconds]}`. `jobs.rerank` is a named step.
- `backend/search/jobspy_details.py`: flags cards whose fetch hit 429, failed, or was
  skipped after a 429 (`description_retry`). Empty pages are not flagged.
- `backend/search/adaptive.py`: flagged cards go to a retry list; after the checkpoint,
  up to 3 passes wait 30/60/120 s (cancellable), then retry; still unread → dropped as
  "rate-limited or failed; not read after retries". `collection.py` lets a rate-limited
  board be asked again during the retry and reports each detail notice once.
- Frontend: `LatencyPanel.vue` on all three stages; kept jobs expand to the collected
  description; "Raw API response" on Ingestion. Mocks and e2e updated.
- Docs: Architecture (collection), DECISIONS 19 Nov (reverses part of 20 Oct), `.env.example`.

## Checks
- `./scripts/check.sh --e2e`: pass (360 Python, 91 unit, 36 browser).
- Not run live against the boards; retry waits are covered by unit tests with fake sleep.

## Next
- Try one live playground ingestion to see how often LinkedIn recovers after 30–120 s.
- Non-200 LinkedIn pages (e.g. 5xx) still count as "no description"; only exceptions
  and 429s are retried.
