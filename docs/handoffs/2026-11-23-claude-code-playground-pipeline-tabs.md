# Playground pipeline tabs

- Tool / model: Claude Code, claude-opus-5-5. Branch: `improve-seniority-matching` (uncommitted).
- Objective: reorganize `/eval` into Upload → Ingestion → Pre-Retrieval → Retrieval →
  Post-Retrieval and remove the Upload benchmark tab. Frontend only; no API change.

## Changed

- `frontend/src/views/EvalView.vue`: five tabs (`?stage=upload|ingestion|pre-retrieval|retrieval|post-retrieval`).
  Ingestion shows only collection results. Pre-Retrieval has sub-tabs A. Job metadata
  (extract, skill fit, metadata filter, per-job metadata) and B. Search queries. Retrieval
  calls `/api/playground/retrieval` with `top_k 0, seniority any, rerank false, fit_weight 0`.
  Post-Retrieval calls it again with the user's rerank/seniority/fit/shortlist options.
  Each button shows its own busy label (`running` ref).
- `frontend/src/components/RankedJobs.vue` (new): metrics + ranked list + marks, with a
  "moved from #N" chip against the Retrieval ranks.
- Removed the benchmark UI, its MSW handler and e2e test. The backend
  `/api/playground/upload-benchmark` and `backend/evaluation/upload_benchmark.py` remain.
- `docs/Architecture.md` §11, `docs/PRD.md` FR-14.

## Checks

`./scripts/check.sh` exit 0 (93 frontend tests, build). `playwright test e2e/playground.spec.ts`
3 passed, including axe. Not checked live against real boards.

## Open

- Post-Retrieval runs the search again rather than reusing Retrieval's output, because
  the endpoint does both in one call. Embeddings are cached, so the extra cost is small.
- Decide whether to delete the unused upload-benchmark backend endpoint and module.

## Follow-up: vector record in Ingestion, arrangement select removed

- `collection.vector_record(job)` (extracted from `vectorize_jobs_to_db`, same output) returns
  the embedded text and Chroma metadata. `IngestionPlayground.records` (aligned with `jobs`,
  kept out of `PlaygroundJob` so later requests stay small). Regenerated OpenAPI types.
- Ingestion cards show "Vector DB record". The "Filter arrangement by" select is gone:
  collection always applies the text work-arrangement filter, as a real search does.
- `tests/test_playground.py` asserts the records. Check exit 0; playground e2e 3 passed.

## Follow-up: leaner Chroma metadata (real searches)

- `vector_record`: dropped `original_content` (rebuilt by `collection.posting_text`, used in
  `retrieval.py`; old records still use theirs). Added rule-based `seniority_level`
  (`preferences.explicit_level`), `min_years_exp` (`stated_experience_years`, -1), `city`
  (`locations.city`, new), `work_arrangement` (`filters.work_arrangement`), `posted_at_ts` (-1).
- Every posting gets a new version ID once. Nothing filters or ranks on the new fields yet;
  evaluation-manager review is needed before any penalty uses them.
- Tests: `test_embedding_text.py`. Check exit 0 (425 Python, 93 frontend).
- City/country: `locations.place(location)` replaces `city()`; records carry `city` and
  `country`. AU metros named anywhere win; country only when stated or implied by an AU
  state or city. Suburbs not in `METROS` (e.g. Osborne Park) stay as the suburb name.
