# Post-Retrieval six-step funnel (playground)

- Tool / model: Claude Code, claude-opus-5-5. Branch: improve-seniority-matching.
- Objective: replace the playground's 8-step + experimental Post-Retrieval with a linear
  scoring funnel over Retrieval's list, using Pre-Retrieval's career level and years.

## Changed
- New `backend/search/post_retrieval.py`: `seniority_multiplier`, `funnel` (dedupe,
  seniority x RRF re-sort, pool cap, sigmoid cross-encoder or min-max RRF fallback,
  final = rerank x seniority x dismissal, cut, hydrate shortlist only).
- `POST /api/playground/post-retrieval`; `/retrieval` is now plain hybrid search returning
  `score` (RRF) per job. Removed from it: top_k, seniority, description_years, rerank,
  fit_weight, posting_metadata; `RankedJob.above_level/fit`.
- `ranking.fusion_scores`; `retrieve_relevant_jobs(with_scores=)`; `retrieval.posting_key`.
- Removed `skill_fit.blend`/`ranking_score` (only the fit blend used them).
- UI: four controls; Post-Retrieval needs Pre-Retrieval › A built; per-job score line.

## Checks
- `./scripts/check.sh --e2e`: 436 Python, 94 frontend, build, 36 e2e passed (one stale e2e
  string fixed and rerun).

## Open
- Real searches unchanged (still binary seniority sort, RRF-fused rerank, dismissal reorder).
- Multipliers untuned; no labelled recall comparison yet (evaluation manager).
- Index `seniority_level` collapses lead/staff/principal into senior; `intern` maps to entry.
- dismissal_multiplier is always 1.0 in the playground.
