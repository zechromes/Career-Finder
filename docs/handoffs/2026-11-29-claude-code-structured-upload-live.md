# Real uploads use the structured pipeline; years rule combined

- Tool / model: Claude Code, claude-opus-5-5. Branch: improve-seniority-matching.

## Changed
- `POST /api/resumes/upload` now calls `structured_upload.extract` (resume check and
  RAG-schema call in parallel, mapped onto `ResumeProfile`) instead of
  `classify_and_extract_resume`. The old function stays for the Playground "current"
  option and the fast pipeline's fallback. Test mock in `tests/test_web_contract.py`
  moved to `structured_upload.extract`.
- Playground Post-Retrieval: years rule has two options. Both apply the overall years
  multiplier; `skill_score` adds +/-0.1, `skill_penalty` takes min(overall, worst skill).
  `overall` removed from schema, UI and generated types. Step cards removed from the stage.
- Docs: `docs/Architecture.md` upload section and post-retrieval years rule.

- Upload extraction default model is now `claude-haiku-5-5` (`upload_model_id`;
  `OPENAI_UPLOAD_MODEL` still overrides). The resume check stays on OpenAI `gpt-4o-mini`.
  This also changes the Playground "current"/"structured" default and the upload
  benchmark baseline.

- Phase 3 (Find opportunities) now runs Pre-Retrieval -> Retrieval -> Post-Retrieval
  (`backend/search/service.py`): metadata `where` on the shared index (ANDed with the
  version scope; `shared_index.corpus` keys its cache by it), `QUERY_BUILDER=architect`
  (new default, falls back to hyde), RRF with no rerank, then `post_retrieval.funnel`
  (pool 150, top 50, skill_score). Dismissal preferences moved into the funnel's sorts.
  Shortlist selector removed from Review; `top_k` still accepted, unused by searches.
  This closes the skill_groups gap above: architect builds its own groups and keyword lines.

## Superseded gap
- The structured schema has no `skill_groups` or `keyword_queries`; the architect
  builder no longer needs them, but `QUERY_BUILDER=evidence|skills|hyde` still do.

## Checks
- `./scripts/check.sh`: 448 Python tests OK; frontend 91/92, the failure is
  `tests/json-block.spec.ts` (untracked JsonBlock component, no Pinia in its test),
  not from this work. No e2e run, no live model run, no matching comparison
  (`scripts/measure_matching.py`) for either ranking change.

## Next
- Backend + evaluation manager: migrate real query building; compare before/after on
  labelled cases.

## Cover letter (added later the same day)
- `POST /api/searches/{id}/cover-letter`: one Claude call (`backend/profiles/cover_letter.py`,
  schema `backend/schemas/cover_letter.py`), saved as `cover_letter` on the job row.
  Prompt follows a careers-service cover letter guide without naming it. `runs_api` now
  shares `_write_for_job` between tailored resume and cover letter.
- Frontend: "Cover letter" tab on job details (`CoverLetter.vue`, `LetterSheet.vue`).
- Also fixed `e2e/playground.spec.ts`, which still asserted the removed Post-Retrieval step cards.
- Checks: 453 Python OK; all 36 e2e pass; frontend unit 91/92 (same json-block failure).
  No live Claude run of the letter prompt.
