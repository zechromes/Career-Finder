# Career Finder

Upload a resume, check the extracted profile, search job boards, and see how well
each job fits, with every verdict backed by quotes from the posting and your
resume.

Live demo: https://career-tracker.fly.dev

- **Vue 3** frontend, **FastAPI** backend.
- Jobs from LinkedIn, Indeed, SEEK, Google Jobs and Adzuna.
- Hybrid retrieval (OpenAI embeddings in Chroma + BM25).
- Each shortlisted job assessed independently by Claude, GPT and Gemini.

## Quick start

```bash
conda activate job-tracker                 # or any Python env with the deps
python -m pip install -r backend/requirements.txt
cp .env.example .env                       # first time: optional settings
./run_app.sh
```

Open http://localhost:5173. The API runs on http://127.0.0.1:5000 (Swagger at
`/docs`). Scanned resumes need Tesseract (`brew install tesseract`). Full setup,
configuration and checks: [DEVELOPMENT.md](docs/DEVELOPMENT.md).

### API keys

Model and job-board API keys are entered in the app, not in `.env`:

1. Open **Settings** in the top-right corner (or http://localhost:5173/settings).
2. Paste a key into each provider's field and press **Verify & save**. The key is
   checked with the provider first and saved only if it is accepted.

| Provider | Needed for | Get a key |
| --- | --- | --- |
| OpenAI | Resume upload, requirement extraction, embeddings, GPT evaluation (**required**) | https://platform.openai.com/api-keys |
| Anthropic | Claude evaluation, tailored resumes and cover letters | https://console.anthropic.com/settings/keys |
| Google Gemini | Gemini evaluation | https://aistudio.google.com/apikey |
| SerpApi (optional, paid) | Google Jobs board | https://serpapi.com/manage-api-key |
| Adzuna (optional) | Adzuna board; needs the app ID and the key | https://developer.adzuna.com/ |

Keys are stored encrypted in your browser (IndexedDB), never on the server. The browser
sends them with each request; the server uses them for that request and the search it
starts, then forgets them. The page shows only the last 4 characters, and **Remove**
deletes a key from this browser. Clearing site data removes saved keys. Opening
Settings re-checks each saved key with its provider and flags one that is rejected
(for Adzuna this uses one request of its quota). Boards and models with no key are
skipped, and the search form says so before you start. When a browser
sends no key, the server's environment variable (`.env`) is used, so on a hosted server
leave provider keys out of `.env` unless you mean to pay for every visitor. Keys saved
in `data/api_keys.json` by earlier versions are no longer read; enter them again in
Settings, then delete that file.

The **Cache** section of Settings lists each local cache under `storage/cache/` with its size
and can clear one or all of them (not while a search or upload is running). Caches
rebuild on the next search; profiles and saved searches are not affected.

Caches and the `/eval` playground are for the server's operator. Set `ADMIN_TOKEN` in
`.env`, then enter that token once under **Settings → Cache** to unlock both in that
browser (it is kept encrypted with the API keys). Without a configured token they are
closed to everyone, unless `CAREER_SINGLE_USER=1` marks a local, one-person install.

## Hosting with Docker

One container serves both the API and the built frontend. Locally, run
`docker compose up --build` (http://localhost:8000; stop with `docker compose down`).
It reads `.env` and shares `storage/` with `./run_app.sh`, so don't run both at once.
On a host, build and run the image directly:

```bash
docker build -t career-tracker .
docker run -p 8000:8000 -e ADMIN_TOKEN=<long random value> -v career-data:/app/storage career-tracker
```

Profiles, runs and caches live on the volume at `/app/storage` (`storage/` locally);
without it they are lost on every redeploy. Run exactly one container with one worker (no autoscaling or
scale-to-zero). Set only `ADMIN_TOKEN` on the host: leave provider keys and
`CAREER_SINGLE_USER` unset, and serve it over HTTPS. `.env` is never copied into the image.

## Using it

1. **Upload** a PDF resume (≤ 5 MB, ≤ 20 pages). Claude Haiku 5.5 extracts a profile.
2. **Review** the profile, then choose target roles, locations, boards and filters.
3. **Search.** Boards are searched within a shared budget, jobs are ranked
   against your profile, and the shortlist appears right away while Claude, GPT
   and Gemini assess each job against the same requirement list.
4. **Read the results.** Each model scores the job from 1 to 10 and the job shows
   their average. The verdict comes from the average: 8–10 Strong match, 5–7 For
   review, 1–4 Not recommended (For review until every model has finished). Per
   requirement, each model marks met / partial / not met / unknown with quotes.
5. **Act.** Save, Dismiss (optionally with a reason, which lowers similar jobs in
   future searches) or mark Applied. Generate a **Tailored resume** for a job: it
   reorders and rewords only what your resume already says, and flags anything
   to check before sending, and a one-page **Cover letter** built the same way,
   which also uses facts from a web search about the company and lists the pages
   they came from.
   Export to CSV or Excel.
6. **Continue.** Find more jobs, retry failed boards or evaluations, or reopen a
   saved resume later from **Saved resumes**.

The `/eval` page is a pipeline playground for running one stage on its own.

**Privacy.** There are no user accounts: anyone who can reach the server can see
saved resumes, so keep run URLs private. Runs expire after seven days; saved
resumes stay until you delete them. Resume and posting text are sent to OpenAI,
Anthropic and Google for extraction and evaluation. See the app's `/privacy` page.

**Limits.** Matching accuracy hasn't been measured on held-out human labels.
Postings are never checked for being still open. Board coverage depends on rate
limits and the collection budget.

## Documentation

| Document | Contents |
| --- | --- |
| [docs/PRD.md](docs/PRD.md) | Product requirements and acceptance criteria |
| [docs/Architecture.md](docs/Architecture.md) | How the pipeline, storage and API work |
| [docs/stack.md](docs/stack.md) | Languages, frameworks, libraries and models used |
| [docs/UI_DESIGN.md](docs/UI_DESIGN.md) | Colours, type, components, pages and accessibility rules for the interface |
| [docs/DEVELOPMENT.md](docs/DEVELOPMENT.md) | Setup, configuration, checks, scripts, tracing |
| [docs/DECISIONS.md](docs/DECISIONS.md) | Dated decisions and rejected proposals |
| [docs/ROADMAP.md](docs/ROADMAP.md) | Open work |
| [AGENTS.md](AGENTS.md) | Rules for coding agents and contributors |
| [docs/agent-workflow.md](docs/agent-workflow.md) | Agent roles, tool setup, orchestration and handoffs |
| [docs/archive/](docs/archive/) | Superseded guides and old handoff notes |

API reference: [frontend/openapi.json](frontend/openapi.json).
