# Fast upload pipeline (playground only)

- Tool/model: Claude Code, claude-opus-5-5. Branch: improve-seniority-matching (uncommitted).
- Objective: cut upload latency (~50 s, output-bound at ~5k tokens) by splitting the work,
  first as a playground option beside the current single call.

## Changed
- `backend/profiles/fast_upload.py` (new): code splits sections by heading vocabulary
  (plural-insensitive); in parallel: `resume.validate` (existing check), one light-model call
  per entry section (`FAST_SECTION_MODEL`, default gpt-4o-mini), one skills call; then one
  judgment call with the configured upload model (skill groups, keyword queries, target
  roles, career level, headline, summary). Years = union of paid job/internship months in
  code. Evidence is produced with its entry, so no copied `entry` key. Falls back to the
  single call when fewer than two headings or no entry section is found.
- `backend/schemas/resume.py`: SectionEntry, SectionExtraction, SkillsExtraction, ProfileJudgment.
- `backend/profiles/upload.py`: `upload_model_id()`, optional model on the single call.
- Playground upload: `pipeline` (current | fast) and `model` form fields; response `model`
  describes what ran. UI: Pipeline select, Section model field.

## Checks
- `./scripts/check.sh` pass (371 Python); playground e2e pass. Splitter checked locally on the
  saved resume text (all 6 headings found after the plural fix). No live model call run.

## Next (evaluation manager)
- Compare current vs fast on real resumes: latency, Upload check, skill groups, years and
  career level. Then replay the labeled pilot with both profiles before using it for uploads.
- Real uploads still use the single call; progress UI for uploads not built yet.
