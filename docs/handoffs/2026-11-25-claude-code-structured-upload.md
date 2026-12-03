# Structured resume extraction in the playground upload stage

- Tool / model: Claude Code, claude-opus-5-5. Branch: improve-seniority-matching.
- Objective: add the RAG schema in `docs/Resume_extraction_structure.md` as an upload
  pipeline. Playground only (user decision); real uploads unchanged.

## Changed
- `backend/schemas/resume.py`: `StructuredResume` and its parts, matching the doc's schema
  and enums.
- New `backend/profiles/structured_upload.py`: system prompt is the doc text up to
  `### INPUT RESUME`, read at call time, plus one line that treats the resume as evidence.
  The resume goes in the user message. The document check runs in parallel. `to_profile`
  maps the result onto `ResumeProfile` so the upload check and later stages work.
- `POST /api/playground/upload`: `pipeline=structured`; the response has a new `structured`
  field (raw JSON, null for the other pipelines).
- `EvalView.vue`: "Structured: RAG schema" option and a "Structured JSON" tab; MSW mock updated.
- Test: `test_upload_can_run_the_structured_pipeline` (mocked model).

## Mapping decisions
- relevant_domain_years -> years_of_experience; total_work_years -> total_years_experience
  (rounded); target_titles -> preferred_domains; bm25_queries -> keyword_queries;
  semantic_queries -> skill_groups; caveats -> experience_evidence.
- semantic_queries use the earlier skill-group method (user request): competency_area,
  skills (every primary skill in one group) and a 15-35 word job-ad sentence. The doc's rule
  and schema block were updated; field descriptions reuse `SkillGroup`'s.
- competition -> hackathon, volunteer -> other, freelance -> job; executive -> senior.
- Follow-up: top-level `name` added to the schema (prompt rule 7) and mapped to
  `ResumeProfile.name`. Still no headline. The JSON tab now shows the raw structured output
  for the structured pipeline (mapped profile otherwise); the separate Structured JSON tab is gone.
- Array-length limits are stated in the prompt only, not enforced in code.

## Checks
- `./scripts/check.sh`: passed (443 Python, 94 frontend, build). No e2e run.

## Open
- No live model run; prompt adherence and schema compatibility with each provider's
  structured-output mode are unverified.
- Not in the upload benchmark; no labelled comparison against current/fast (evaluation manager).
