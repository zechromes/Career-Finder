# Career Tracker — agent guide

## What this is

Upload a resume → review profile → search job boards → rank matches →
evaluate candidate fit. See README.md and docs/Architecture.md.

## Stack

- Backend: Python, FastAPI (`backend/`)
- Frontend: Vue 3 + Pinia (`frontend/src/`)
- Evaluation providers: Gemini, Claude, GPT (app settings, not dev tooling)

## Commands

- Install: `python -m pip install -r backend/requirements.txt -r requirements-dev.txt`,
   then `cp .env.example .env` on first install (frontend deps install on first run)
- Run both: `./run_app.sh` (API on http://127.0.0.1:5000, Vite on http://localhost:5173)
- Run backend: `python -m uvicorn backend.app:app --host 127.0.0.1 --port 5000` (one worker only)
- Run frontend: `cd frontend && npm run dev` (`npm run dev:mock` for a mock API, no keys)
- Check everything: `./scripts/check.sh` (add `--e2e` for browser workflows)
- Matching accuracy: `python -m scripts.measure_matching labels.json`

More setup detail: docs/DEVELOPMENT.md.

## Layout

- `backend/` — FastAPI app code
- `frontend/` — Vue 3 app (`frontend/src/`)
- `scripts/` — maintenance commands (check, measure_matching)
- `integrations/` — optional services
- `tests/` — Python regression tests
- `docs/` — guides; `docs/prompts/` holds LLM prompts read at runtime
- `docs/handoffs/` — cross-tool handoff notes

## Conventions

- New Python imports use `backend.*`; shared paths via `backend/paths.py`
- Never hand-edit generated API types; regenerate from backend contracts
- Preserve the single-worker lifecycle, cancellation and targeted retries
- Academic study/projects never count as professional employment years

## Rules

- The user's instructions take precedence over this file and the skills
- Smallest coherent change for the requested outcome; no unrelated cleanup
- Preserve existing user changes, saved data and compatibility entry points
- Never put secrets, resumes or private run data in logs, fixtures,
   docs or commits — use synthetic examples
- Don't describe checks as passing if they were skipped
- Resolve routine choices yourself; ask only about material product or scope
   decisions (this wins over personal "always stop and ask" guidelines)
- Scoring/ranking/evidence changes need evaluation review
   (see agents/skills/evaluation-manager/SKILL.md)

## Roles and multi-agent work

Before role-specific work, read the matching skill:

| Role | Skill |
| --- | --- |
| Project manager | `agents/skills/project-manager/SKILL.md` |
| Evaluation manager | `agents/skills/evaluation-manager/SKILL.md` |
| Structure maintainer | `agents/skills/structure-tidier/SKILL.md` |
| Frontend engineer | `agents/skills/frontend-engineer/SKILL.md` |
| Backend engineer | `agents/skills/backend-engineer/SKILL.md` |
| Test engineer | `agents/skills/test-engineer/SKILL.md` |

Orchestration, handoffs, tool setup and cross-tool workflow: `docs/agent-workflow.md`
