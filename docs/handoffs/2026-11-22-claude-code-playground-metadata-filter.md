# Playground metadata pre-filter

- Tool / model: Claude Code, claude-opus-5-5. Branch: `improve-seniority-matching` (uncommitted).
- Objective: experiment with pre-filtering collected jobs by extracted metadata instead of
  text, in the playground only. Collection caches (searches, descriptions, index) were
  cleared first at the user's request.

## Changed

- `backend/search/metadata_filter.py` (new): `filter_reasons(meta, work_type, profile, table)`.
  Rules: stated `work_mode` ≠ chosen arrangement; `seniority.label` (not low confidence) more
  than one level above the profile's `career_level`; skill-fit `would_drop` (required skill
  or overall years gap > 2). Unknown values keep the job.
- `POST /api/playground/metadata-filter` (no model call); schemas `MetadataFilterRequest`,
  `MetadataFilterResult`, `MetadataFilterPlayground`. Regenerated OpenAPI types.
- `EvalView.vue`: Ingestion "Filter by: Text | Metadata" (metadata sends `work_type: any` to
  collection), "Apply metadata filter" button, per-job kept/dropped chip, Retrieval ranks
  only kept jobs; metrics still use the whole collected pool so filter misses count.
- `tests/test_metadata_filter.py` (new), `docs/Architecture.md`.

## Checks

`./scripts/check.sh` passed (422 Python, 93 frontend, build). No live run.

## Open

- Real searches still filter by text. Level allowance (+1) and the 2-year gap are untuned.
- Exclusions, explicit seniority, employment type and work rights are not metadata rules yet.

## Follow-up (2026-11-23): years-only drop + requirement-fit blend

Offline test in the user's playground tab (185 jobs, 85 marks, 43 relevant; queries HyDE +
Role ads + Skills; rerank off; metrics over top 50 with the playground's definitions):

| Variant | R@15 | R@50 | CP | CR | relevant lost |
|---|---|---|---|---|---|
| no filter, retrieval order | 21% | 49% | 58% | 58% | 0 |
| years-only drop, retrieval order | 21% | 70% | 65% | 73% | 2 |
| + fit blend w=0.5 / 1 / 2 | 26/30/30% | 63/60/65% | 78/86/86% | 68/67/76% | 2 |
| level rule (old filter) | 23% | 74%* | 70% | 68% | 9 |

*inflated: pool shrank to 66. Weight chosen on the same labels (no held-out set yet).

- `metadata_filter.py`: level rule removed; drops on work mode (if chosen) and years only.
- `skill_fit.py`: `ranking_score` (None when nothing measurable), `blend` (weighted RRF of
  retrieval order and fit order; unscored stay at retrieval rank).
- Playground retrieval: `fit_weight` (0/0.5/1/2) + `posting_metadata` aligned with `jobs`;
  fetches top_k=0, blends, then applies the shortlist; `RankedJob.fit`. UI select + fit chip.
- Tests in `test_skill_fit.py`, `test_metadata_filter.py`, `test_playground.py`. Check passed
  (424 Python, 93 frontend, build). Backend restart needed; not yet verified live in the UI.
- Open: exact-ID skill matching (no aliases) still undercounts fit; validate w on new labels.

## Live check on a second pool (2026-11-23)

Pool 168 jobs, 87 marks (42 relevant), queries HyDE + Role ads + Skills, Top 50, run in the UI:

| Config | R@15 | R@50 | CP | CR |
|---|---|---|---|---|
| no filter, fit off | 17% | 62% | 55% | 60% |
| years filter, fit off | 19% | 69% | 61% | 64% |
| years filter, fit off + rerank | 19% | 60% | 61% | 60% |
| years filter, fit 0.5 | 21% | 64% | 71% | 57% |
| years filter, fit 1 | 29% | 67% | 75% | 58% |
| years filter, fit 2 | 29% | 67% | 73% | 56% |
| years filter, fit 2 + rerank | 26% | 64% | 73% | 56% |
| no filter, fit 1 / 2 | 29% / 29% | 60% / 64% | 77% / 73% | 52% / 55% |

Blend gain replicates (top 15: 7–8 relevant → 12). Fit 1 ≈ fit 2; rerank does not help.
Fit scores of top-15 jobs span only 0.57–0.67, so small fit differences decide order.
