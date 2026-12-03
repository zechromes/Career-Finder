# Playground Generation stage: compare evaluation models

- Tool / model: Claude Code, Opus 5.5. Branch: `improve-seniority-matching` (uncommitted).
- Objective: a 6th playground tab that assesses Post-Retrieval's shortlist with Gemini,
  Claude, GPT and a local Ollama model, and scores each one against the user's own verdicts.

## Changed

- `backend/evaluation/providers.py`: `PLAYGROUND_DEFAULTS` adds `ollama` (default `qwen3:8b`,
  `OLLAMA_EVALUATION_MODEL`, `OLLAMA_BASE_URL`) through `ChatOpenAI` pointed at Ollama's
  OpenAI-compatible API. It needs no new dependency, uses 1 worker, a 600 s timeout and no
  strict schema. `EVALUATION_DEFAULTS` and `evaluation_model_options` are unchanged, so searches
  and Settings never offer Ollama.
- `backend/evaluation/telemetry.py`: `ollama` label.
- `backend/schemas/playground.py`, `backend/routers/playground.py`: `POST /api/playground/generation`
  (profile, jobs, shortlist, providers), with models running in parallel and one shared
  `RequirementLoader`. It rebuilds the full posting with `vector_record` plus `posting_text`.
  It returns a 422 for a stale shortlist. Failures are reported per job, never as a verdict.
- `frontend/src/views/EvalView.vue`: the "6. Generation" tab has model checkboxes and a
  comparison table (assessed, failed, seconds, matches your verdicts). Each job card shows every
  model's verdict and its rationale. Verdicts are saved in localStorage under
  `playground-generation-verdicts`.
- Types and OpenAPI regenerated; the mock, e2e test, `tests/test_generation.py`, `.env.example`
  and `docs/Architecture.md` §11 are updated.

## Checks

`./scripts/check.sh --e2e`: 442 Python tests, 94 frontend tests, the build and 36 browser tests
all pass. Providers are mocked, and no live model call was made.

## Open

- Not run live. Ollama was not running here, and whether `qwen3:8b` produces the full
  `JobEvaluation` schema reliably is untested.
- Agreement with your verdicts on a handful of jobs is not an accuracy measure. It needs many
  labelled jobs, and the verdicts aren't kept separate from tuning.
- Every run is a live call per job per model, plus one requirement extraction (OpenAI) per job.
- Next role: evaluation manager, to run it on labelled shortlists.

## Follow-up: new evaluation prompt (affects real searches too)

- `RECRUITER_PROMPT` (`backend/evaluation/candidate_fit.py`) replaced with the user's version.
  It adds the transferable-skill vs core-stack rule and the C#/.NET example. The appended
  "copy requirement fields" text in `providers.py` is removed because the new prompt covers it.
- The model now returns `AssessmentOutput` (`backend/schemas/evaluation.py`), where each
  verdict carries only `requirement_id`, `verdict` and `resume_quotes`, and there is no
  `candidate_requirements`. `align_assessment` fills in the shared fields and returns a full
  `JobEvaluation`, so the saved results and the API are unchanged. The copy-and-compare check
  and the `_copy_text` helper are gone. Verdicts no longer carry an `explanation`.
- The cache key includes the prompt and schema, so earlier cached assessments are not reused.
- Checks: `./scripts/check.sh` exits 0 (442 Python tests, 94 frontend tests, build). No live
  model run, and no comparison against a labelled baseline: the evaluation manager should
  compare the old and new prompts before trusting the not_suitable shift.
