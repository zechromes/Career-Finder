# Keep entry start dates on saved profiles

- Tool / model: Claude Code, claude-opus-5-5. Branch: `improve-seniority-matching` (uncommitted).
- Objective: save each resume entry's start date so per-skill years can later be
  computed from `start`/`end` × `type` × `hard_skills` without parsing entry text.

## Changed

- `backend/schemas/resume.py`: `start` moved from `SectionEntry` to `EntryEvidence`.
- `backend/profiles/fast_upload.py`: no longer drops `start` when saving `entry_evidence`.
- `tests/test_fast_upload.py`: asserts saved entries keep `start`/`end`.
- Regenerated `frontend/openapi.json`, `frontend/src/types/api.d.ts`.

## Decisions

- No migration: old profiles load with `start = ""` (per-skill years unknown until re-upload).
- The standard upload path also uses `EntryEvidence`, so its model output now includes `start`.

## Checks

`./scripts/check.sh` passed (406 Python tests, frontend tests, build). No live model call;
`upload_benchmark` not rerun on the standard path.

## Follow-up: posting metadata keeps only evidenced values

`backend/search/posting_metadata.py` (`posting-metadata-v2`): a salary, seniority,
education, closing date or experience requirement whose quote is missing or not in the
title/description is cleared (seniority → `unknown`); years requirements must quote a
number; trailing punctuation no longer fails a quote. Tests in
`tests/test_posting_metadata.py`; spec and DECISIONS updated. Check passed (408 tests).
Then `posting-metadata-v3`: seniority must quote a level word (`LEVEL_PATTERNS`,
`executive`) or a years figure, else `unknown` (409 tests passed).
Fields with no evidence field (work mode, employment type, hours, notes, skills) are
not verified by code.

## Follow-up: playground metadata view

`frontend/src/views/EvalView.vue`: a job with metadata spans the full width; description
(evidence quotes marked, `frontend/src/utils/evidenceHighlight.ts`) beside a field list.
Test: `frontend/tests/evidence-highlight.spec.ts`. Check passed; not viewed in a browser
(no metadata mock; needs a live extraction).

## Next

Alias table, keyword-query filter, HyDE format, seniority ranks, per-skill years
(see conversation order); each measured with `scripts/measure_matching.py`.
