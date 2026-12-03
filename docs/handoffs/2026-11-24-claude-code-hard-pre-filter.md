# Hard pre-filter in Pre-Retrieval (playground)

- Tool / model: Claude Code, claude-opus-5-5. Branch: improve-seniority-matching.
- Objective: normalize the user's side with ingestion rules and build a hard ChromaDB `where`
  so dense and BM25 search scan only eligible jobs. Playground only.

## Changed
- `backend/search/metadata_filter.py`: rewritten. `user_metadata` (place, work_arrangement,
  posted_at_ts cutoff, years_exp, target_seniority), `where_clauses`/`where`, `preview`
  (in-memory Chroma). Old LLM-metadata `filter_reasons` removed.
- `POST /api/playground/pre-filter` replaces `/metadata-filter`; `RetrievalRequest.where`.
- `retrieve_relevant_jobs(where=...)` and `shared_index.corpus(where=...)`; refused with a
  shared-index scope (shortcut comment).
- `EvalView.vue`: "Hard pre-filter" panel in Pre-Retrieval A; Retrieval sends `where`.
- Tests: `tests/test_metadata_filter.py` rewritten; e2e step and MSW mock added.

## Decisions (user-confirmed)
- Playground first; unknown values ("" place, "unknown", -1) keep the job.
- Location, work arrangement and freshness only; seniority and years never filter.

## Checks
- `./scripts/check.sh --e2e`: all passed (unit, build, 36 e2e).

## Open
- No labelled before/after recall comparison yet (evaluation manager).
- Post-Retrieval still derives years/level from the profile itself; it does not read the
  pre-filter's `years_exp`/`target_seniority` (same source, so same values).
- Real searches unchanged; would need the where ANDed with the version scope and the corpus
  cache keyed by it.
