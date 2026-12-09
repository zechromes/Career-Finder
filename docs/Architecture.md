# Architecture

How Career Tracker works, from resume upload to evaluated results. Checked against
the code on 17 November 2026. Setup and commands are in [DEVELOPMENT.md](DEVELOPMENT.md);
why things are the way they are is in [DECISIONS.md](DECISIONS.md).

## Overview

```mermaid
flowchart TD
    U[Upload PDF] --> P[Local text / OCR, then one OpenAI profile extraction]
    P --> C[User reviews profile and confirms preferences]
    SP[Reopen saved profile] --> C
    C --> B[Collect, filter and deduplicate postings; record drops]
    B --> R[Hybrid retrieval: dense + BM25, fused with RRF]
    R --> S[Shortlist published as pending rows]
    S --> Q[Shared requirements: cache or OpenAI extraction]
    Q --> A[Claude] & G[GPT] & M[Gemini]
    A & G & M --> V[Validate each assessment as it arrives]
    V --> J[Merge into the job row; update UI over SSE]
    J --> W[Save / act / export / tailored resume]
    J --> F[Find more jobs] --> B
    Q -. failure .-> E[Failure checkpoint]
    V -. failure .-> E
    E --> T[Targeted retry; successes kept] -.-> Q
```

After shortlisting, the diagram is one posting's path; postings move through it
independently. An [animated flowchart](images/application-workflow-flowchart.html)
([GIF](images/application-workflow-flowchart.gif)) also exists, but it predates
30 October 2026 and still shows the old computed score as the verdict.

| Component | Responsibility | Code |
| --- | --- | --- |
| Vue 3 + TypeScript, Pinia, Tailwind | Screens, preferences, results, job actions | `frontend/src/` |
| FastAPI routers | Validate HTTP requests, delegate to handlers | `backend/app.py`, `backend/routers/` |
| Profiles | PDF/OCR, profile extraction, saved profiles, tailored resume | `backend/profiles/` |
| Search | Orchestration (`service.py`); collection and job boards (`ingestion/`, `ingestion/boards/`); query building (`queries/`); indexing, retrieval, filters, ranking (`matching/`) | `backend/search/` |
| Evaluation | Shared requirements, providers, validation, retries | `backend/evaluation/` |
| Run state | Workers, locks, cancellation, snapshots, retention | `backend/runs.py`, `backend/runs_api.py` |
| Schemas | Pydantic contracts (source of `frontend/openapi.json`) | `backend/schemas/` |

The backend must run as **one Uvicorn worker**: active runs, locks and cancellation
flags live in process memory. Work is still concurrent inside that process (thread
pools for collection and provider calls). POST and PUT requests are limited to 30
per minute per client address (HTTP 429). There are no user accounts. Instead each
browser gets a random `career_owner` cookie (HttpOnly, SameSite=Lax, Secure over HTTPS)
from `backend/owners.py`. Runs and saved profiles store its SHA-256 hash, and one
middleware returns 404 for any `/api/runs|searches/{id}` or `/api/profiles/{id}` path
owned by another browser; `GET /api/profiles` lists only the caller's profiles.
Background autosave acts as the run's owner. Data saved before ownership existed has
no owner and is hidden unless `CAREER_SINGLE_USER=1` (local single-person installs
only). Behind a TLS proxy, start Uvicorn with `--proxy-headers` so the cookie is Secure.

API keys belong to the browser, not the server. Settings verifies a key
(`POST /api/settings/keys/{provider}/verify`, nothing saved) and stores it AES-GCM
encrypted in IndexedDB under a non-extractable key (`frontend/src/utils/keyVault.ts`).
`api()` sends every key as an `X-Key-<VARIABLE>` header (underscores as hyphens);
`backend/api_keys.py` middleware puts them in a context variable that `models.py` and
the paid boards read, falling back to `.env`. Worker threads start in a copy of the
request context (`copy_context().run`, `observability.submit`), so a search keeps its
browser's keys in memory until it finishes. The model availability cache is keyed by
provider and a key fingerprint. The served page sends a strict Content Security Policy
(`backend/pages.py`) that allows the inline theme script only by hash, since any script
on the page could decrypt the keys.

Cache settings (`/api/settings/cache*`) and the playground (`/api/playground*`) are
operator-only (`backend/operator_access.py`): one middleware returns 403 unless the
request's `X-Key-ADMIN-TOKEN` header matches `ADMIN_TOKEN` (constant-time) or
`CAREER_SINGLE_USER=1`. With no `ADMIN_TOKEN` set they are closed. The operator enters
the token under Settings → Cache; the browser keeps it in the key vault.

## 1. Upload and profile extraction

Code: [upload.py](../backend/profiles/upload.py), [structured_upload.py](../backend/profiles/structured_upload.py), [extraction.py](../backend/profiles/extraction.py).

`POST /api/resumes/upload` checks the filename, content type, PDF signature and
content: at most 5 MB and 1–20 pages; encrypted, unreadable and oversized-page PDFs
are rejected. Text is extracted locally; scanned pages use Tesseract OCR locally
(`OCR_LANGUAGES`). Two OpenAI calls then run in parallel: a resume check
(`OPENAI_RESUME_CHECK_MODEL`, default `gpt-4o-mini`) and one structured request that fills
the schema in [Resume_extraction_structure.md](prompts/Resume_extraction_structure.md): filters,
retrieval and evaluation context (`OPENAI_UPLOAD_MODEL`, default `claude-haiku-5-5` with
reasoning off, using the Anthropic key from Settings). That file holds the whole prompt:
the rules and schema above `### EXAMPLE` are the system message; the one-shot example
and the resume form the user message. Code maps the result onto the profile. There is no model selector in the app. The schema has no skill groups or keyword lines, so a real
search builds one query from all skills and no keyword queries until query building
moves to the query architect.

Responses: 201 with the run ID; 400/413/422 for invalid or non-resume documents;
503 for provider or structured-output failures. A failed upload creates no run and
saves no PDF. A successful upload stays in memory until the first search starts or
the profile is saved, so an abandoned upload never reaches disk and is lost on restart.

The profile lists every resume heading, keeps extra sections (projects,
certifications, volunteering) under their own headings, suggests target roles with
a reason, and records per-entry evidence used by retrieval (type, end date, a
posting-style summary, hard and soft skills). The original resume text is kept with
the profile so evaluators can quote what extraction missed. Projects are evidence
for skills only; academic study and projects never count as professional years.
`years_of_experience` is whole years (rounded down) of full-time paid work relevant to the
target roles: unpaid or under-6-month internships, hackathons and non-technical roles don't
count, and graduates whose technical work is mostly internships or projects get 0 or 1.
`total_years_experience` is all paid work in any field, internships included, rounded to the
nearest year. The fast playground pipeline asks its judgment call for the first and counts the
second from entry dates. Saved profiles keep their earlier, possibly fractional, years.

## 2. Profile review and preferences

Code: [search/service.py](../backend/search/service.py), [profiles/service.py](../backend/profiles/service.py).

The user edits the profile, then picks target roles (at least one), locations
(empty means worldwide; suggestions via Photon), boards (at least one), posting
age, work arrangement, exclusions and seniority. Confirming starts the search
worker; nothing searches before that.

Shortlist: fixed. Post-Retrieval reranks the top 150 and sends the top 50 to
evaluation (`RERANK_POOL`, `SHORTLIST` in [search/service.py](../backend/search/service.py)).
`top_k` is still accepted and saved for older clients but no longer read by a search.

Seniority defaults to automatic early-career ordering (section 4). Explicit levels
filter by title terms; saved `any` means All levels.

A confirmed search automatically saves the profile, preferences and PDF (also when
no jobs match). Continued workspaces update their saved profile. Once a workspace
has assessments, confirming a changed profile returns 409: start a new search instead.

## 3. Collection

Code: [collection.py](../backend/search/ingestion/collection.py), [adaptive.py](../backend/search/ingestion/adaptive.py),
[filters.py](../backend/search/matching/filters.py), [seek.py](../backend/search/ingestion/boards/seek.py),
[google_jobs.py](../backend/search/ingestion/boards/google_jobs.py), [locations.py](../backend/search/ingestion/locations.py),
[adzuna.py](../backend/search/ingestion/boards/adzuna.py), [postings.py](../backend/search/ingestion/postings.py)
(field parsing, age and location filters, deduplication).

### Boards

| Board | Collector | Notes |
| --- | --- | --- |
| LinkedIn | JobSpy, `fetch_description=False` | Descriptions come from the app's own detail fetch (cache, title-first selection, budget), 2 s between job pages. The job page's repost date replaces the card date. |
| Indeed | JobSpy, `fetch_description=True` | Inline descriptions. Empty location searches its country indexes. |
| SEEK | Direct collector on `au.seek.com` | Undocumented endpoint; 20 pages max per query, ≥1 s between requests, 30 s timeout, 5 MiB cap, shared cooldown on 403/429, no proxy or bypass. SEEK's terms require written consent for automated scraping. |
| Google Jobs | SerpApi (`SERPAPI_API_KEY`) | Off by default; each page (≤10 jobs) is one paid search. Locations resolved through SerpApi's free Locations API. Australia and New Zealand are unsupported and skipped at no cost. Web collection only. |
| Adzuna | Official API (`ADZUNA_APP_ID`, `ADZUNA_APP_KEY`) | 50 jobs per page; at most `ADZUNA_MAX_REQUESTS` (2) per search. Returns description snippets only. One supported country per search, taken from the location. |

Greenhouse, Lever and Glassdoor were removed; saved preferences drop them.
`JOB_SEARCH_PROVIDER=adzuna` is a separate legacy/CLI path.

### Adaptive web collection

Web searches share one budget across boards, roles and locations:

| Setting | Default | Max |
| --- | ---: | ---: |
| `JOB_COLLECTION_MAX_BATCHES` (collector calls) | 30 | 100 |
| `JOB_COLLECTION_MAX_DETAILS` (non-LinkedIn description fetches during the rounds; the rest are read after) | 60 | 500 |
| `JOB_COLLECTION_MAX_SECONDS` (hard limit on the whole collection, reads and retries included) | 300 | 3600 |

Searching runs every batch unless every stream runs dry or the time limit passes. At the
limit, searching, description reads and retries stop; jobs already read are kept and
unread cards are dropped as "Collection limit: time limit reached". A call already in
flight finishes first, so a collection can run slightly past the limit.

1. Visit every board/role combination once before expanding any; then extra
   locations. Native batch sizes: LinkedIn 10, Indeed 20, SEEK 20.
2. Filter early by location, age, exclusions and available work-type/seniority
   evidence; deduplicate against this search and previously collected jobs.
3. Pick small description batches by title overlap, reserving about 25% for
   exploration. Inline and cached text is used before fetching. **LinkedIn** cards
   instead go to a background thread that reads every description at LinkedIn's pace
   (one page per 2 s) while the rounds continue, outside the detail limit. Before any
   description fetch, on every board (search rounds, checkpoint, background reads and
   retries), a card whose company (legal suffixes ignored), title and city match a kept
   posting from another board is dropped as a duplicate instead of fetched. Cards that
   arrive with their description are left to the merge, which keeps the longer text.
4. Expand the streams with the best eligible-unique yield; stop exhausted or
   repeated-page streams. Previously seen full pages can advance so Find more
   reaches new jobs.
   Deduplication also merges the same job on two different boards (same company,
   ignoring legal suffixes, title and city) even when the descriptions differ, keeping
   the longer description.
5. **Checkpoint:** when rounds end, every waiting card's description is read with
   no detail limit (only cancellation or the time limit stops it), the LinkedIn thread finishes
   its queue, and then rate-limited or failed descriptions are retried. There is no cap on the
   eligible pool: every job with a usable description that passes the filters is kept.

Batch counts are collector operations, not HTTP requests; JobSpy paginates and
fetches internally. Jobs without a usable description are
dropped. Direct Python/CLI callers keep fixed collection unless they pass `adaptive=True`.

### Filters, deduplication, rate limits

Location matching ([locations.py](../backend/search/ingestion/locations.py)) normalizes
state/country aliases, includes a curated set of Australian metro suburbs for
capital-city searches, requires multiword places to match completely, and rejects
explicit state/country conflicts. No geocoding. Work arrangement uses structured
type first, then contextual phrases; unknown arrangement fails an explicit filter.
Seniority filters use title word boundaries.

Duplicates merge on canonical URL, or on normalized company/title/location plus
description similarity ≥ 0.95 (descriptions under 100 characters are not merged).

A listing request answered with 429 and no rows is retried once after 30 s; then
the board stops for that search only. There is no cross-search cooldown, so a new
search can retry immediately.

Description fetches that a board rate-limits (HTTP 429) or that fail are not dropped
as "no description". After the search rounds and the description checkpoint, those
cards are retried before the search ends, waiting 30 s, 60 s and 120 s between
passes (at most 3.5 minutes; cancelling stops the wait). A 429 still stops the rest
of the current pass. Cards still unread are dropped as "rate-limited or failed; not
read after retries"; only a page that loads without a description is "no usable
description". Rate limits are logged on the server and shown as a
calm "fewer jobs from some boards" note, never as an error. Other source errors
keep partial results and are shown; **Retry scraping** reruns the failed boards
with the confirmed inputs.

### Ingestion record

Every posting dropped by location, age, a filter, a missing description, a limit
or deduplication is counted by stage, reason and board in the run's
`ingestion.json`, with a bounded sample (120 filtered, 60 description, 60 limit,
50 duplicate; descriptions cut at 6,000 characters). It observes and never
changes eligibility. Cache-hit searches record no drops. Code:
[ingestion_log.py](../backend/search/ingestion/ingestion_log.py).

## 4. Indexing and retrieval

Code: [shared_index.py](../backend/search/matching/shared_index.py), [ranking.py](../backend/search/matching/ranking.py),
[retrieval.py](../backend/search/matching/retrieval.py), [hyde.py](../backend/search/queries/hyde.py),
[embedding_text.py](../backend/search/matching/embedding_text.py).

**Index.** Postings are embedded with OpenAI `text-embedding-3-small` and stored in
a shared Chroma index (`storage/cache/job_index/`, HNSW `ef_search=500`). Job text is the
title and description with recognized company-intro, benefits, legal and
application sections removed (heading-based, so some boilerplate can remain);
company and location stay in metadata, and the full posting is restored for
evaluation. The full description is stored once in metadata (`job_description`);
the evaluation text is rebuilt from it ([`posting_text`](../backend/search/ingestion/collection.py)).
Records also carry rule-based, normalized fields for `where` filters
([`vector_record`](../backend/search/ingestion/collection.py)): `seniority_level` (the Seniority
filter's title words: graduate, entry, junior, mid, senior or unknown; mixed titles are
unknown), `min_years_exp` (largest stated requirement, -1 if none), `skill_years` (a JSON
string of years stated per skill phrase, for example `{"aged care": 2}`; read only by the
Playground's per-skill years rule, [`skill_years`](../backend/search/matching/skill_years.py)), `city` and `country`
(lowercase, [`locations.place`](../backend/search/ingestion/locations.py): a recognized AU city
named anywhere wins, so "Osborne Park, Perth WA" is perth; otherwise the first location
part without state, country or postcode; the country only when stated or implied by an AU
state or city, and empty when the last part is unrecognized, as in "Perth, Scotland"),
`work_arrangement` (remote, hybrid, on-site or unknown) and `posted_at_ts` (Unix seconds,
-1 if undated). Nothing filters or ranks on them yet. Postings are versioned by content; each search saves `job_scope.json`
with its eligible version IDs, and retrieval filters to that scope. Versions unseen
for seven days are removed on later writes. Vectors are cached by model, text
policy and content hash in `storage/cache/job_embeddings/` (30-day reuse).

**Queries.** `QUERY_BUILDER` chooses how the profile becomes queries:

| Builder | Queries |
| --- | --- |
| `architect` (default since 29 Nov 2026) | The query architect's plan, as in the Playground's Pre-Retrieval: job ads, skill groups and keyword lines, each family a third; on failure falls back to `hyde` |
| `hyde` | `evidence`, with role titles replaced by up to three model-written job ads (weights 0.4 / 0.35 / 0.25 of the role vote) |
| `evidence` | Role titles, evidence-weighted skill groups, keyword lines, one query per resume entry |
| `skills` | Roles and skill groups only; entries weight the skills they use |
| `legacy` | One query per role, all skills, recent work, other sections |

Votes before normalization: roles 0.5, skills 1, experience 1, soft skills 0; each
family's vote is split among its queries, then all weights sum to 1 (roles 20%,
skills 40%, experience 40% under `evidence`). Defaults live in
`DEFAULT_RETRIEVAL_WEIGHTS`; `RETRIEVAL_WEIGHTS` (JSON) overrides them, and an
invalid value stops retrieval with an error.

- **Entry strength** = recency × type. Recency 1.0 (ongoing or ended within a year),
  0.6 (2–3 years or undated), 0.3 (older). Type: job 1.0; internship, project,
  other 0.8; hackathon, education 0.6.
- **Skill groups:** a listed skill scores 0.5 plus the strength of each entry that
  shows it, ×1.5 when a target role names it. Skills no entry shows and no role
  names are dropped (under `skills`, kept at 0.2). A group's share is the average
  of its kept skills, so long weak lists don't outweigh short strong ones. Each
  group is searched as its extracted 15–35 word job-ad sentence.
- **Keyword lines:** two or three lines, one per target role track, each of 5–6
  co-occurring terms backed by entry evidence, never mixing unrelated stacks; weighted
  at the average score of the kept skills they name; a line naming none is skipped.
- **Experience:** one query per entry (summary and hard skills), weighted by
  strength × relevance; the top 8 are kept.
- **Skill names** match whole words after light stemming; "Docker (basics)" is
  Docker, "Git/GitHub" counts both sides.
- **HyDE ads** are written from the roles, eight strongest skills, two strongest
  entries, career level and years (`OPENAI_PROFILE_MODEL`). Ads asking for more
  years than the profile has are dropped. They are searched densely only (no
  BM25) and cached in `storage/cache/hyde_queries/` with no expiry. On failure the role
  titles are used and generation isn't retried for five minutes.

**Fusion.** Every query yields a dense ranking and a BM25 ranking over cleaned job
text. Weighted reciprocal rank fusion (constant 60) adds `weight / (60 + rank)`.
The candidate window is 3 × K (floor 50), or the whole pool when needed. RRF
values are orderings, not probabilities.

**Real searches** run the Playground's Pre-Retrieval → Retrieval → Post-Retrieval
([metadata_filter.py](../backend/search/matching/metadata_filter.py),
[post_retrieval.py](../backend/search/matching/post_retrieval.py)):

1. *Pre-Retrieval*: the locations, work arrangement and posting age become a hard
   Chroma `where`, ANDed with the search's version scope; unknown values keep a job.
   Level and years are passed on, never filtered.
2. *Retrieval*: hybrid search and RRF over every job the `where` keeps, no rerank.
3. *Post-Retrieval*: `funnel` with the `skill_score` years rule. Jobs matching a
   dismissal preference (section 7) sort after the rest at both sorts; seniority
   applies only when Seniority is Automatic. The top 150 go to the cross-encoder
   (`RERANKER`; min-max RRF when off or failed), and the top 50 are evaluated.

The shortlist is then published as pending rows before any evaluation finishes.

## 5. Shared requirements

Code: [requirements.py](../backend/evaluation/requirements.py), [schemas/evaluation.py](../backend/schemas/evaluation.py).

Each posting's requirements are extracted once, without the resume, so every model
judges the same list. Policy `requirements-v5`, model `REQUIREMENT_EXTRACTION_MODEL`
(default `gpt-4o-mini`), 90 s timeout, strict JSON schema:

1. Number the posting's lines; the model returns requirements with inclusive
   `source_start`/`source_end` line ranges, section, importance (`must_have`,
   `nice_to_have`, `unclear`) and type.
2. Reject reversed, out-of-range or blank ranges; copy the original lines into
   `job_quote` (the model never writes quote text).
3. Reject empty or duplicate criteria; clear unsupported section labels.
4. Assign source-ordered IDs (`req_001`, …) and freeze the list.

Invalid output gets one correction retry with field-specific feedback; a persistent
failure blocks that posting's assessments (no per-model fallback). Concurrent
providers share one result per posting. Valid results are cached in
`storage/cache/job_requirements/` for seven days (≤ 1,000 entries), keyed by posting
content, model, prompt, schema and version; no candidate data. Line ranges prove
where a quote came from, not that the summary or importance is right.

## 6. Evaluation

Code: [providers.py](../backend/evaluation/providers.py), [orchestration.py](../backend/evaluation/orchestration.py),
[candidate_fit.py](../backend/evaluation/candidate_fit.py), [evidence.py](../backend/evaluation/evidence.py),
[runtime.py](../backend/evaluation/runtime.py).

**Availability check.** Each search starts one tiny request per model (no resume or
posting text, cached 10 minutes) in the background; evaluation waits at most 20 s
for it. A model with exhausted quota, rejected credentials or an unavailable model
is skipped and listed under "Some models were skipped"; its jobs are saved for
**Retry skipped models**. A retry rechecks only the models it would call. Timeouts
and brief rate limits do not skip a model. `CAREER_EVALUATION_PREFLIGHT=false`
disables the check.

**Providers.** Claude, GPT and Gemini batches run concurrently, each in waves of 15
jobs with its own worker pool. One model's verdict never skips another; no failed
request is sent to a different provider.

| Setting | Claude | GPT | Gemini |
| --- | --- | --- | --- |
| Default model | `claude-sonnet-5-5` | `gpt-6.1-terra` (low reasoning) | `gemini-4-hydrogen` (low thinking) |
| Workers (cap 8) | 4 | 4 | 2 |
| Request timeout | 180 s | 180 s (`GPT_EVALUATION_TIMEOUT_SECONDS`, 30–600) | 90 s |
| SDK retries | 1 | 1 | 0 (shared pacing/backoff, up to 2 app retries) |
| Other | 16,000 output tokens | Strict JSON schema | `GEMINI_EVALUATION_RPM` 0 = no pacing; 3 consecutive 429s stop the batch |

**Assessment.** Each model gets the frozen requirements, the candidate context
(every profile section plus the original resume text), the posting and the
selected roles. It must return exactly one verdict per requirement ID (`met`,
`partial`, `not_met`, `unknown`), and each verdict carries only `requirement_id`,
`verdict` and 1–3 verbatim `resume_quotes` (`AssessmentOutput`). The model never echoes
the requirement text, importance, quote, section or type; `align_assessment` copies them
from the shared list, so they are always exact. A requirement the resume doesn't
mention is `not_met` with no quote. Missing an adjacent or transferable skill (AWS vs.
GCP, React vs. Vue) is `review`; missing a core stack, primary platform or hard
prerequisite (a licence, a clearance, C#/.NET with no adjacent evidence) is `not_suitable`.

Since 30 November 2026 each **model returns a 1–10 `fit_score`** (`score_method`
`model-score-v1`) and the backend derives its category from the band: 8–10
`strong_match`, 5–7 `review`, 1–4 `not_suitable` (`fit_category_from_score`). The job's
verdict is the band of the models' average score, rounded to one decimal, once every
model has finished; saved runs without scores keep the older rule where any disagreement
is `review`. All three models run at low reasoning (`evaluation_reasoning_options`).
Between 30 October and 30 November the model returned the category itself
(`model-decision-v1`). It may set aside a seniority
rule only with a quoted reason in `rule_exception`. The backend still validates
schema, IDs and quotes (job and resume quotes checked against source text; failed
evidence becomes unknown), and still computes the old rubric, but only stores it as
`rubric_score`, `rubric_category`, `rubric_reason` for comparison against labels:

| Importance | Weight | | Verdict | Credit |
| --- | ---: | --- | --- | ---: |
| must_have | 2 | | met | 1 |
| nice_to_have | 1 | | partial | 0.5 |
| unclear | 1 | | unknown / not_met | 0 |

`score = round(100 × Σ weight×credit / Σ weight)`; an evidenced mandatory mismatch
caps at 39 (excluded); strong match needs every mandatory criterion met and ≥ 80;
otherwise review, capped at 79.

Invalid assessments get one retry with safe validation feedback (field paths, no
returned values). A `minimum_professional_years` claim must be backed by a shared
`must_have` quote or be null.

**Combining.** The combined verdict needs every model the job was sent to to agree;
otherwise it is **For review**. Agreement counts are shown separately and are not
confidence. New jobs are ordered by verdict, then shortlist rank (`shortlist_rank`).
Older saved jobs keep their numeric scores (final average with all three scores,
labeled provisional average with two). Assessments from different requirement
lists are never combined.

**Private cache.** Successful assessments are reused for seven days under the saved
profile (or run), ≤ 1,000 entries per owner, keyed by candidate context, roles,
posting, provider/model, prompt, schema and policy. Evidence checks rerun on hits;
failures are never cached; entries are deleted with their owner.

## 7. Results, actions and follow-ups

**Live updates.** The browser follows `GET /api/searches/{id}/progress` (SSE events
`phase_update`, `profile_extracted`, `scrape_progress`, `job_evaluated`,
`run_completed`, `run_failed`, `run_deleted`) and polls the snapshot about every
1.5 s as a repair path. Snapshots are authoritative; reading one never reruns work.

**Results UI.** Grid and table views, filters, sorting, pagination; page, filters
and sort survive a trip to job details (in memory). Verdicts use one shared chip
style ([fitCategory.ts](../frontend/src/utils/fitCategory.ts)). The details page has
Overview, Job description, Evaluation evidence, Tailored resume and Cover letter tabs (`section`
query parameter). Evidence is a compact list per model, sorted not met → partial →
unknown → met (required first), filterable by verdict, with quotes collapsed.
Postings are always labeled unverified. **Date added** is when a job first entered
the workspace.

**Actions.** Save, Dismiss and Applied (`GET/PUT /api/searches/{id}/actions`). Flags
are owned by the saved profile when there is one, otherwise by the run, keyed by
normalized posting URL (≤ 10,000 keys per owner). The browser keeps pending edits
in localStorage and retries on reopen; a stale sync response cannot overwrite a
newer edit.

**Dismissal preferences** ([preferences.py](../backend/search/matching/preferences.py)).
Dismiss takes an optional reason; it affects only the ordering of *future*
shortlists, never fit verdicts, prompts or the shared index.

| Reason | Lower-priority matches | Not inferred |
| --- | --- | --- |
| Role | Same title after case/whitespace normalization | Synonyms, related roles |
| Location | Same stated location after normalization | Suburb → city, unknown locations |
| Seniority | Same explicit title level (graduate, entry, junior, mid, senior) | Unmarked or mixed titles |
| Salary | Stated pay wholly below the user's minimum, same currency (AUD, USD, GBP, EUR, CAD, NZD) and period (hour/year), near a pay label | Bare `$`, open ranges, conversions |
| Other / none | No ranking effect | — |

Title, location and seniority come from the stored job, not the client. Invalid
feedback returns 422 without changing the action; `dismissal: null` clears it;
restoring the job removes it. Feedback follows the saved profile.

**Job-action labeled dataset** ([action_dataset.py](../backend/evaluation/action_dataset.py)).
Every action update syncs `storage/data/evaluation_datasets/<id>/` (`dataset.json`,
`reviews.json`), one per saved profile or run: Applied → `strong_match`; dismissed
for role or seniority → `not_suitable`; other dismissals keep their reason with no
fit label. Undo removes the label; hand-edited labels are never replaced. Errors
are logged after the action is saved. Nothing deletes these folders automatically.

**Tailored resume** ([tailoring.py](../backend/profiles/tailoring.py),
[TailoredResume.vue](../frontend/src/components/TailoredResume.vue)).
`POST /api/searches/{id}/tailored-resume {key}` makes one Claude call
(`CLAUDE_EVALUATION_MODEL`, strict schema) that selects, orders and rewords the
uploaded resume for that posting without adding facts. The prompt lives in
[Resume_tailoring_prompt.md](prompts/Resume_tailoring_prompt.md): the recruiter role and
rules before `### EXAMPLE` are the system prompt; the one-shot example and the
job/resume input are the user prompt. Skills and figures not
found in the resume text are flagged "Check before sending"; requirements the
resume doesn't show are listed apart. The call runs outside the run lock; the
result is saved as `tailored_resume` on the job row and survives retries. Layout
follows a professional resume guide, single-column and ATS-friendly;
Download PDF prints only the sheet with zero page margins.

**Cover letter** ([cover_letter.py](../backend/profiles/cover_letter.py),
[CoverLetter.vue](../frontend/src/components/CoverLetter.vue)).
`POST /api/searches/{id}/cover-letter {key}` makes two Claude calls. The first
researches the company with Anthropic's server-side web search (up to 5 searches;
only the company, title and a 2,000-character posting excerpt are sent, never the
resume) and returns 3–6 facts with their cited URLs. If it fails, the letter is
written from the posting alone. The second call, like the tailored resume, takes its
system and user prompts from [Cover_letter_prompt.md](prompts/Cover_letter_prompt.md)
and writes a one-page letter: sender, date, recipient and subject (a contact person or reference
number only when the posting gives one), "Dear Recruitment Manager" otherwise, an
opening on why this company that names one or two researched facts, 2–3 paragraphs
matching 3–5 key criteria with resume evidence and how it carries over to the
position, and a closing that asks for an interview. Candidate facts come only from the
resume and company facts only from the posting or the research; salary and
apologetic phrasing are excluded. Code fixes the greeting and the sign-off ("Yours
sincerely" after a named greeting, else "Yours faithfully") and flags sentences whose
figures appear in none of the sources. The cited URLs are saved as `sources` and
listed under the letter. Saved as `cover_letter` on the job row.

**Find more jobs** reruns collection (bypassing the collection cache), skips
postings already shortlisted, and appends the new batch; the shortlist size applies
to the new batch only. It notes when nothing about the search is new and the last
search was under an hour ago, and reports how many postings were already present.

**Exports.** CSV and Excel downloads; values longer than Excel's 32,767-character
cell limit continue in extra columns; text is not treated as formulas.

## 8. Failures, retries, cancellation

| Failure | Result | Recovery |
| --- | --- | --- |
| Invalid PDF or classification failure | No run, no saved PDF | Fix the upload |
| Board failure | Other boards continue; error kept | Retry scraping |
| Board rate limit | Board stops for this search; quiet note | New search any time |
| Requirement extraction invalid twice | That posting's assessments fail | Retry failed evaluations |
| Assessment invalid twice | That provider/job fails | Retry failed evaluations |
| Quota, credentials, model access | Model skipped or stopped | Fix configuration, then retry |
| Cancel | Later work and late writes blocked; completed results kept | — |

Retries run only the failed provider/job pairs, reuse frozen requirements and keep
successes. Retry progress has its own counters (`retry_total`, `retry_done`); the
results page groups failures by model and reason. Old error text stays in saved
runs until a retry actually recomputes the work. Cancellation can't interrupt a
request already in flight. Deleting a run with an active worker returns
`deletion_pending: true` and removes files when the worker exits.

## 9. Storage and caches

| Location | Contents | Lifetime |
| --- | --- | --- |
| `storage/runs/<id>/` | Run state, resume PDF and context, shortlisted IDs, assessment journal, failure checkpoints, exports, `ingestion.json` | 7 days from creation; checked on requests and at startup |
| `storage/data/profiles/<id>.json`, `storage/data/profiles/<id>/` | Saved profile, preferences, flags, dismissal feedback, PDF, context | Until deleted |
| Owner `evaluations/` | Private assessments | 7 days, ≤ 1,000 per owner |
| `storage/data/evaluation_datasets/<id>/` | Job-action labels | Until deleted by hand |
| `storage/cache/job_collections/` | Complete identical-search results | 15 min (max 24 h), ≤ 256 entries |
| `storage/cache/job_descriptions/`, `storage/cache/linkedin_descriptions/` | Public descriptions | 7 days |
| `storage/cache/job_index/` | Shared posting vectors | Versions unseen 7 days removed |
| `storage/cache/job_embeddings/` | Job vectors | 30-day reuse |
| `storage/cache/job_requirements/` | Shared requirement lists | 7 days, ≤ 1,000 |
| `storage/cache/hyde_queries/` | HyDE ads | No expiry |
| Browser localStorage | Action copies, pending edits, view choice, playground relevance marks | Until cleared |

The collection cache key covers policy version, provider, ordered roles, locations
and boards, budgets, seen postings, filters and posting age; empty, failed and
cancelled collections are never cached, and a cached result does not mean a
vacancy is still open. Loading a saved profile can recover missing jobs from the
run's assessment journal (after backing up the snapshot). All of these paths are
git-ignored and private; code changes never migrate or delete them.

## 10. HTTP API

`frontend/openapi.json` and `/docs` on the running API are the full reference.
Hidden `/api/runs/...` aliases and `POST /api/searches` remain for old clients.

| Route | Purpose |
| --- | --- |
| `POST /api/resumes/upload` | Upload and extract; 201 with run ID |
| `PUT /api/searches/{id}/confirm-profile` | Save profile and preferences, start searching |
| `GET /api/searches/{id}` / `.../progress` | Snapshot / SSE stream |
| `POST /api/searches/{id}/find-more` | Append a new batch |
| `POST /api/searches/{id}/find-jobs` | Legacy form search |
| `POST /api/searches/{id}/retry-scraping` | Rerun failed boards (202) |
| `POST /api/searches/{id}/retry-evaluations` | Rerun failed or skipped assessments |
| `POST /api/searches/{id}/cancel` | Cooperative cancel |
| `GET/PUT /api/searches/{id}/actions` | Job flags and dismissal feedback |
| `POST /api/searches/{id}/tailored-resume` | Tailored resume for one job |
| `POST /api/searches/{id}/cover-letter` | Cover letter for one job |
| `GET /api/searches/{id}/exports/{file}` | CSV/Excel |
| `DELETE /api/searches/{id}` | Delete a run |
| `GET/POST /api/profiles`, `PUT/DELETE /api/profiles/{id}` | Saved profiles |
| `GET /api/profiles/{id}/resume` | Saved PDF |
| `POST /api/profiles/{id}/searches[?fresh=true]` | Continue linked run, or start fresh |
| `POST /api/playground/{upload,ingestion,pre-filter,queries,retrieval}` | Playground stages |
| `GET /api/playground/ingestion/progress` | Status and kept-job count of the playground ingestion in flight; polled each second for its progress bar |
| `GET /api/config`, `/api/models/resume`, `/api/models/evaluation`, `/api/locations/suggest` | UI configuration |

Browser routes: `/`, `/profiles`, `/run/:runId`, `/run/:runId/results`,
`/run/:runId/job?job=<key>`, `/privacy`, `/eval`. Fresh opens start at `/`;
refreshes keep the current page.

## 11. Pipeline playground

`/eval` (no header link) runs one stage alone; nothing is saved and searches are
untouched. Each stage as a black box (input, method, output); dotted lines are inputs reused
from an earlier stage. An [interactive version](images/playground-pipeline-flowchart.html)
also exists:

```mermaid
flowchart TD
    subgraph S1["1 · Upload — POST /upload"]
        I1[/"PDF resume<br/>pipeline: current, fast or structured"/]
        M1["Local text, OCR for image-only pages<br/>one profile-model extraction call<br/>upload_check against the resume's own text"]
        O1[/"ResumeProfile + UploadCheck<br/>suggested roles, career level, relevant years"/]
        I1 --> M1 --> O1
    end
    subgraph S2["2 · Ingestion — POST /ingestion"]
        I2[/"Preferences: target roles, locations,<br/>boards, work type, posting age"/]
        M2["Live board collection, cache bypassed<br/>filter, deduplicate, record drops<br/>collection.vector_record per kept job"]
        O2[/"Kept jobs + Vector DB records<br/>focused text and Chroma metadata<br/>dropped jobs with stage and reason"/]
        I2 --> M2 --> O2
    end
    subgraph S3["3A · Pre-Retrieval: hard pre-filter — POST /pre-filter"]
        I3[/"Profile, locations, work type, posting age<br/>+ Vector DB metadata"/]
        M3["Normalize the user side with ingestion rules<br/>build a Chroma where; unknown values kept<br/>preview in an in-memory Chroma; no model call"]
        O3[/"Chroma where + kept or dropped per job<br/>years_exp and target_seniority as soft signals"/]
        I3 --> M3 --> O3
    end
    subgraph S4["3B · Pre-Retrieval: search queries — POST /queries"]
        I4[/"Profile + target roles"/]
        M4["Query architect: one cached model call<br/>code enforces counts and years limits"]
        O4[/"Weighted queries: job ads, skill groups,<br/>keyword lines"/]
        I4 --> M4 --> O4
    end
    subgraph S5["4 · Retrieval — POST /retrieval"]
        I5[/"Ingestion jobs + weighted queries<br/>+ where + profile"/]
        M5["Throwaway Chroma index<br/>dense and BM25 over eligible jobs only<br/>weighted reciprocal rank fusion"]
        O5[/"Every eligible job ranked<br/>with its fused RRF score"/]
        I5 --> M5 --> O5
    end
    subgraph S6["5 · Post-Retrieval — POST /post-retrieval"]
        I6[/"Ranked list + jobs<br/>+ career level and relevant years from 3A"/]
        M6["Deduplicate, seniority multiplier, cap rerank pool<br/>cross-encoder or normalized RRF<br/>final = rerank × seniority (+ per-skill years score), cut top_k"]
        O6[/"Shortlist with full postings,<br/>rank move and the scores behind it"/]
        I6 --> M6 --> O6
    end
    subgraph S7["6 · Generation — POST /generation"]
        I7[/"Shortlist + profile + chosen models"/]
        M7["One shared requirement extraction per posting<br/>evaluate_jobs per model, in parallel<br/>failures reported, never a verdict"]
        O7[/"Per job and model: fit category, rationale,<br/>missing skills, or an error"/]
        I7 --> M7 --> O7
    end
    O1 --> I2
    O2 --> I3
    O3 --> I5
    O4 --> I5
    O5 --> I6
    O6 --> I7
    O1 -.-> I3 & I4 & I5 & I7
    I2 -.-> I3
    O2 -.-> I5 & I6
```

Tabs follow the pipeline: Upload, Ingestion, Pre-Retrieval (A. hard pre-filter;
B. search queries), Retrieval (hybrid search over every job, returning each
job's fused RRF score, no rerank or seniority) and Post-Retrieval (a six-step scoring funnel
over that list, each job showing its move from its Retrieval rank and the scores behind it). **Upload** extracts a PDF (one OpenAI call) and checks the profile against
the resume's own text ([upload_check.py](../backend/evaluation/upload_check.py)).
**Ingestion** collects live, bypassing the collection cache, and lists kept and
dropped jobs with reasons; its target roles start as Upload's suggested roles. Each kept job
also shows its Vector DB record, the embedded text and Chroma metadata from
`collection.vector_record`, the same function a real search indexes with.
**Build pre-filter**
(`POST /api/playground/pre-filter`, no model call) normalizes the user's side with the
ingestion rules: Ingestion's locations through `locations.place` to lowercase city/country,
the work arrangement through `filters.work_arrangement`, and the posting age to a
`posted_at_ts` cutoff. It turns only these non-negotiable preferences into a Chroma `where`,
each clause also accepting the unknown value ("" place, `unknown` arrangement, `-1` date), so
only a stated mismatch drops a job. Seniority and years never filter (on 85 labelled jobs a
level rule removed 7 of 43 relevant ones); `years_exp` and `target_seniority` are shown and
passed forward as soft signals. The per-job preview runs the same `where` in an in-memory
Chroma over Ingestion's `vector_record` metadata. Retrieval passes the `where` to
`retrieve_relevant_jobs`, so dense search and the BM25 corpus cover only eligible jobs, while
its metrics still count the whole collected pool. Playground only: a shared-index scope with
a `where` is refused ([metadata_filter.py](../backend/search/matching/metadata_filter.py)). **Retrieval** ranks the Ingestion jobs against the
Upload profile in a throwaway index with the same fusion as a search, using the queries from
Pre-Retrieval › B. Those come from the playground-only **query architect**
([query_architect.py](../backend/search/queries/query_architect.py)), which replaces the playground's
earlier query families, experiments and role ads. One cached model call (the profile model,
sent career level, relevant years, target roles as `preferred_domains`, skills and entry
evidence, never the resume text or name) returns, for any industry, `hyde_ads` (2–3
market-style ads, one per career track, with real-posting seniority wording), `skill_groups`
(3–4, foundational field skills included) and `keyword_queries` (2–3 lines of 5–6
co-occurring terms). Code enforces the counts again (3 ads, 4 groups, 3 lines), at most 5
de-duplicated terms per group, and drops an ad whose stated minimum years (a range counts by
its minimum, the posting rule) exceed the profile's. Evidence backing is left to the prompt:
literal word matching would drop the foundational skills it asks for. Ads are searched
densely (`Job ad: `), groups densely and by BM25, keyword lines by BM25 only (`Keywords: `).
Each family gets a third of the weight, split evenly (untuned). A failed call is a 502, never
a fallback. Real searches still use `retrieval_query_weights`. **Post-Retrieval**
(`POST /api/playground/post-retrieval`, [post_retrieval.py](../backend/search/matching/post_retrieval.py))
takes Retrieval's ranked list and the jobs (rebuilding their indexed metadata with
`vector_record`, no new search) plus `career_level` and `relevant_years_experience` from
Pre-Retrieval › A, never re-derived. Steps: (1) deduplicate by URL or title/company/location;
(2) multiply each RRF score by `seniority_multiplier` and re-sort, so buried junior roles reach
the rerank pool; (3) cap the rerank pool (50/100/150/all, default 100); (4) score the pool with
the local cross-encoder, sigmoid-normalized to 0–1, or, when it is off (toggle or
`RERANKER=off`) or fails, min-max-normalized RRF scores; (5) `final = rerank × seniority ×
dismissal` (dismissal is 1.0 here), sort and cut (15/50/100/all, default 15); (6) swap in the
full posting for the shortlist only. `seniority_multiplier` is the lower of a level rule
(intern 0, graduate/entry/junior 1, mid 2, senior 3, lead/staff 4, principal 5; a gap of 1, 2,
3+ gives 0.55, 0.15, 0.10) and a years rule (`min_years − (candidate years + 1)`: 1 gives 0.55,
2–3 gives 0.20, 4+ gives 0.10); an unknown level or years on either side leaves it at 1.0. The
Years rule keeps that overall years penalty and adds per-skill years on top: "Per skill: score"
(default) adds ±0.1 to the final score, "Per skill: penalty" takes the lower of the overall and
worst per-skill years step. The
steep tiers keep a mid or senior role from outscoring a relevant entry-level match on a
cross-encoder drop-off alone. The index's `seniority_level` (`preferences.indexed_level`) splits
the senior title words into `principal`, `staff` and `lead` (highest first; "Senior Staff" is
staff); director, head and chief stay `senior`. The search's Seniority filter and dismissal
rules keep the shared `LEVEL_PATTERNS`, where all of these count as senior. Untuned; real
searches keep their own post-retrieval steps. Jobs can be marked Relevant / Not
relevant (stored in localStorage) to show Recall@15/50/100 and @shortlist,
rank-aware context precision and context relevance over marked jobs only.

**Generation** (`POST /api/playground/generation`) assesses Post-Retrieval's shortlist with each
chosen model (Gemini, Claude, GPT, and a local Ollama model) in parallel, using the search's
`evaluate_jobs` on the full posting. One `RequirementLoader` is shared, so every model judges the
same extracted requirements. Nothing is cached. A failed model is reported per job and never
becomes a verdict. Ollama runs through its OpenAI-compatible API (`OLLAMA_BASE_URL`, default
`http://localhost:11434/v1`; `OLLAMA_EVALUATION_MODEL`, default `qwen3:8b`), one job at a time,
and is offered only here, not to searches or Settings. Each job can be given your own verdict
(stored in localStorage), and each model shows how many of your marked jobs it judged the same way.
The tab is in the URL (`?stage=upload|ingestion|pre-retrieval|retrieval|post-retrieval|generation`). Code:
[playground.py](../backend/routers/playground.py), [EvalView.vue](../frontend/src/views/EvalView.vue).

## 12. Observability

Optional LangSmith tracing (setup in [DEVELOPMENT.md](DEVELOPMENT.md#langsmith-tracing)).
Upload, search and retry are separate roots: `resume.upload`; `search.pipeline`
with `jobs.adaptive_collection` → `jobs.batch.<board>` → search, filter,
deduplicate, select and load descriptions, merge; `job.identify_requirements`;
`evaluation.all_providers` → `evaluation.provider_batch` → `evaluation.<provider>`
→ `evaluation.model_request` (an LLM span with provider token usage, cache reads,
TTFT and approximate TPOT); `evaluation.retry`.

Spans export stage names, timings, counts, allowlisted board/provider names and
outcomes. They never export resume or posting text, prompts, completions, raw
errors, paths, profile IDs or job URLs. Implicit LangChain tracing is disabled
inside instrumented stages. Telemetry failures never affect application work.

## Known limits

- Retrieval and assessment accuracy are not measured on held-out human labels;
  the only labels so far are a one-profile pilot (see [ROADMAP.md](ROADMAP.md)).
- Shared extraction makes models consistent, and also shares its mistakes.
- Title screening, location rules and collection budgets can miss relevant jobs.
- Posting availability is never verified.
- Benchmarks of the vector index (5,000 synthetic 1,536-d vectors: 100% unfiltered
  ANN recall@20, warm hybrid retrieval ~18 ms p50 vs ~59 ms before the shared index)
  measure the index, not job relevance. Raw outputs are in [benchmarks/](benchmarks/).
