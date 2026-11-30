# Upload benchmark in the playground

- Tool/model: Claude Code, claude-opus-5-5. Branch: improve-seniority-matching (uncommitted).
- Objective: latency and accuracy of the fast intake path per section model, against the
  current single call, run from the playground so it uses the keys saved in Settings.
  Replaces a standalone script (removed: it could not see Settings keys).

## Changed
- `POST /api/playground/upload-benchmark` (`backend/routers/playground.py`): one PDF,
  `section_models` (1–6, model-ID pattern), `repeats` (1–5), optional `labels` JSON
  (`BenchmarkLabels`). Runs `current:<upload model>` then `fast:<model>` per model, repeats
  interleaved, sequentially in the request (shortcut noted). Failures are recorded runs, not
  errors. Nothing saved.
- `backend/evaluation/upload_benchmark.py`: `score` (labels: years error / null years,
  career level, work and education entry counts, skill recall/precision; label-free upload
  check; agreement with the same repeat's baseline) and `summarize` (median/p90/max,
  success rate, fallbacks, metric means). Metrics are numbers; yes/no as 1.0/0.0.
- Schemas in `backend/schemas/playground.py`; regenerated `openapi.json` and `api.d.ts`.
- UI: "4. Upload benchmark" tab in `EvalView.vue` (models, repeats, optional hand labels,
  latency table, accuracy table, every run's latency). Mock + e2e test.

- Follow-up: the fast path now uses only the light model (`fast_upload.extract(text, model)`):
  sections, skills, judgment and the no-sections fallback. The resume check keeps
  `OPENAI_RESUME_CHECK_MODEL` (default gpt-4o-mini). `judgment_model` removed from the
  benchmark response. Career level and target roles now come from the light model, so
  check `level_correct` against labels before adopting it.

## Checks
- `./scripts/check.sh --e2e` pass (37 browser tests). No live provider run.

## Next (evaluation manager)
- Run on several real resumes with labels (graduate with projects only, overlapping jobs,
  internship-only) and report per-model latency and label metrics. One resume per run;
  combining resumes is manual for now.
