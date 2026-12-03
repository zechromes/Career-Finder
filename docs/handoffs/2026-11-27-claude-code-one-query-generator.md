# One query generator: Stage 1 queries removed

- Tool / model: Claude Code, Opus 5.5. Branch: `improve-seniority-matching` (uncommitted).
- Objective: keep only the better of the playground's two query generators (structured
  extraction's `semantic_queries`/`bm25_queries` vs the query architect), measured on labels.

## Result

Architect won on ranking quality (labeled-pair AUC 0.51 vs 0.44 on pool A, 5/5 paired
samples). Full numbers and limits are in `docs/DECISIONS.md` (27 Nov). Removing the
fields cut extraction from 51.0 s to 45.1 s.

## Changed

- `docs/Resume_extraction_structure.md` (the live prompt): query rules and schema keys removed.
- `backend/schemas/resume.py`: `SemanticQuery` and the two `StructuredRetrieval` fields removed.
- `backend/profiles/structured_upload.py`: no `skill_groups`/`keyword_queries` mapping
  (they stay empty for this pipeline).
- `tests/test_playground.py`: fixture updated; asserts the prompt no longer asks for queries.
- No API contract change (`structured` is a plain dict).

## Checks

- `./scripts/check.sh`: Python 437 OK; frontend 91/92, the failure is the untracked
  `tests/json-block.spec.ts` noted on 26 Nov. No e2e run.
- Live: 5 + 5 extraction runs and 5 architect runs on the labeled candidate.
  Comparison scripts kept outside the repo (they print private data).

## Follow-up: RRF dilution

Measured two-stage fusion and a HyDE weight boost against the current family-thirds
weighting on the same labels; no code change (numbers in `docs/DECISIONS.md`, 27 Nov).

## Follow-up: four reported architect issues

- `backend/search/retrieval.py`: `Job ad: ` stripped before embedding; test in
  `tests/test_hyde.py`. Other three: measured or already correct, no change (DECISIONS 27 Nov).
- `./scripts/check.sh`: Python 437 OK; frontend same single pre-existing failure.

## Follow-up: long-context reranker

Measured gte-reranker-modernbert-base against MiniLM on the labels; no code change
(DECISIONS 27 Nov). Script kept outside the repo.

## Open

- The playground's Retrieval stage runs without the reranker, though both rerankers lifted
  labeled AUC by 0.05–0.10 over hybrid order alone.

- HyDE ads alone ranked best (AUC 0.60 on A+B); worth retesting once a second labeled
  candidate or a held-out split exists.

- Both generators sit near chance on pool A; seniority, not topic, separates its labels.
- One candidate and no held-out split. A profile from this pipeline used in a real
  search would have no skill groups, so `ranking.py` falls back to one all-skills group.
