# Remove posting metadata extraction from Pre-Retrieval (playground)

- Tool / model: Claude Code, Opus 5.5. Branch: `improve-seniority-matching` (uncommitted).
- Objective: remove the LLM "Extract metadata" step from Pre-Retrieval › A, plus "Score skill
  fit", which only consumed its output.
- Removed: `backend/search/posting_metadata.py`, `backend/search/skill_fit.py`,
  `tests/test_posting_metadata.py`, `tests/test_skill_fit.py`,
  `frontend/src/utils/evidenceHighlight.ts` and its spec (only used by the metadata cards).
- Changed: `backend/routers/playground.py` (no `/job-metadata`, `/skill-fit`),
  `backend/schemas/playground.py`, `backend/cache.py`, `backend/routers/cache.py`,
  `backend/paths.py` (no `job_metadata` cache), `EvalView.vue` (tab A is "A. Hard pre-filter"),
  regenerated `openapi.json` / `api.d.ts`, docs (Architecture §11, PRD FR-14, DECISIONS 25 Nov).
- Kept: `docs/Job_ingestion_extract.md` (spec), existing `.cache/job_metadata/` files on disk.
- Checks: `./scripts/check.sh` exit 0 (430 Python tests OK, 92 frontend tests, build);
  `playwright test e2e/playground.spec.ts` 3 passed.
- Next: none.
