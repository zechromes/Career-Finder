# 2026-11-30 · Claude Code · 1–10 scores, Gemini Hydrogen, cover letter research, cleanup

- Tool / model: Claude Code, Claude Opus 5.5. Branch: `improve-seniority-matching`.
- Objective: score fit 1–10, align model reasoning effort, switch Gemini model, improve
  cover letter and tailored resume summary, remove dead code.

## Changed

- Evaluation: each model returns `fit_score` 1–10; the category is derived from it
  (8–10 strong, 5–7 review, 1–4 not suitable); the job's score and verdict come from
  the average of complete models (`orchestration.summarize`). Legacy 0–100 saved scores
  still validate.
- All evaluation models at low reasoning effort; Gemini default is now
  `gemini-4-hydrogen` (`backend/evaluation/providers.py`). Tailoring and cover letters share
  `create_evaluation_llm("claude")`, so they also run at low effort.
- Cover letter: a first Claude call with Anthropic web search (company, title, posting
  excerpt only; never the resume) feeds facts into the letter prompt; cited URLs saved as
  `sources`. Failure falls back to the posting. New `LetterSheet.vue` layout.
- Tailored resume: `profile_points` replaced by a tool-free `summary` paragraph; old
  saved resumes still render their bullet points.
- JobDescription: inline bold split onto its own line is rejoined.
- Removed: `screen_jobs_for_experience`, `bm25_rank`, `/eval/datasets/{id}` page route,
  `ReviewGuide.vue`.

## Checks

- `QUERY_BUILDER=evidence RERANKER=off` unittest: 455/456; the failure
  (`test_default_model_tiers_and_api_labels` expects `gpt-6.1-sol`) predates this work.
- Vitest 93/94 (`json-block.spec.ts` predates this work); `vue-tsc` passes. E2E not run.

## Unresolved

- No live calls: `gemini-4-hydrogen` ID, its `thinking_level`, and web search on the
  account are unverified. The Gemini key's project had hit its monthly spend cap.
- The average-score verdict changes matching behaviour and has not been measured on
  labeled cases (`scripts/measure_matching.py`); evaluation-manager review needed.
- `pre_screen_note` is no longer set by anything but is still copied and stripped.
- Next role: evaluation manager (score-band measurement), test engineer (e2e run).
