# Decisions

Why Career Tracker works the way it does, newest first. Each entry gives the
decision, the reason or evidence, and whether it still holds. Current behavior is
in [Architecture.md](Architecture.md). The original handoff notes and guides these
entries come from are in [archive/](archive/).

"At the user's request" marks product choices made by the owner rather than
measured improvements. Unless stated, no change below was validated on held-out
human labels.

## December 2026

**2 Dec — GPT evaluator defaults to `gpt-6.1-terra`.** At the user's request. The code
already defaulted to Terra; the test, `.env.example` and docs still said `gpt-6.1-sol`
and now match. Profile extraction (`OPENAI_PROFILE_MODEL`) stays on `gpt-6.1-sol`.

## November 2026

**30 Nov — Models return a 1–10 fit score; the verdict is its band.** Each model returns
`fit_score` (1–10) instead of a category (`model-score-v1`); the code maps 8–10 to strong
match, 5–7 to review, 1–4 to not suitable. The job's verdict is the band of the models'
average (one decimal), once every model has finished; disagreeing verdicts no longer force
review on their own. Saved runs without scores keep the old all-must-agree rule. All
three evaluation models now run at low reasoning (Claude Sonnet 5.5 `effort` low, GPT
`reasoning_effort` low, Gemini `thinking_level` low); Claude previously ran at its
default, high. Reason: a graded score shows how close a job is to each band. Effect on
strong-match precision and on labeled cases not yet measured. *Current.*

**27 Nov — Long-context reranker measured, not adopted.** Every MiniLM pair is truncated:
cleaned postings median 857 tokens, profile query 426, so the model sees about the first
254 tokens of each (median 30%) and loses the profile's skills and target roles.
`Alibaba-NLP/gte-reranker-modernbert-base` (8,192 tokens, Apache-2.0, official ONNX) on
the 5 saved architect orders, labeled-pair AUC pool A / A+B: hybrid alone 0.508 / 0.569;
+ MiniLM 0.584 / 0.614; + GTE fp32 0.605 / 0.636 (4/5 samples ahead); GTE int8 0.588 /
0.619. Model alone: MiniLM 0.655 / 0.636, GTE 0.648 / 0.620. CPU time for 165 jobs: MiniLM
4 s, GTE 75 s (int8 79 s). +0.02 AUC for about 18× the time on one candidate; MiniLM kept.
Either reranker clearly beats hybrid order alone, which the playground's Retrieval stage uses. *Current.*

**27 Nov — Query architect review: HyDE marker stripped; acronym rule measured, not
adopted.** Four reported issues. (1) No full-stack/backend track: with no search roles
the architect wrote full-stack/backend ads in 10/10 runs; it follows the search roles when
given, which are the user's scope (see "Silent adjacent-title expansion"). (2) "RAG" and
PyTorch missing: a prompt rule to use acronyms (v4) wrote "RAG" in 5/5 runs but lowered
labeled-pair AUC on pool A+B from 0.554 to 0.519 (every v4 run below every v3 run; one
fixed extracted profile, 5 fresh runs each, gpt-6.1-sol), likely because the acronym
matches the senior AI postings labeled not suitable; reverted to v3. PyTorch appears only in
the resume's skills list, and the prompt drops skills no entry backs. (3) `Job ad: ` was
embedded with the ad text; now stripped before dense search (real and playground). AUC
unchanged (0.511→0.508 A, 0.568→0.569 A+B). `Keywords: ` was already stripped. (4) Skill
groups already split their weight half dense, half BM25. *Current.*

**27 Nov — Query architect fusion: two-stage RRF and a HyDE boost measured, not adopted.**
Concern raised: 10–14 lists in a flat RRF let a job that loosely hits many skill groups beat
a bullseye HyDE match. The fusion is not flat: each family (HyDE ads, skill groups, keyword
stacks) gets a third of the weight, split over its lists, so many skill-group hits cannot
add up past that third. Same 5 saved architect query sets and labels as the entry below,
labeled-pair AUC (random 0.50): current 0.511 / 0.568 (pool A / A+B); two-stage
(weighted dense fusion, weighted BM25 fusion, then 50/50) 0.507 / 0.572; HyDE half, others
a quarter 0.512 / 0.582 (ahead in 5/5 samples on A+B, 3/5 on A); HyDE ads alone
0.524 / 0.600. All within about 0.03 on one candidate with no held-out set, and pool A is
near chance; not enough to retune. *Current weighting kept.*

**27 Nov — Structured extraction no longer writes search queries; the query architect
does.** At the user's request, measured first. On labeled pool A (158 jobs; 27 strong,
33 not suitable, "review" left unlabeled), 5 paired samples (gpt-6.1-sol for both; each
architect run reads the same sample's extraction), hybrid retrieval only (no rerank, no
seniority): labeled-pair AUC architect 0.51 vs Stage 1 0.44 (random 0.50); architect
ahead in 5/5 samples; adding the 10 all-strong applied jobs (pool B), 0.57 vs 0.44.
Recall@40 0.22 vs 0.20; Stage 1 led precision@10 (0.73 vs 0.33, on 3–5 labeled jobs
per top 10). Both are near chance on pool A, whose labels turn on seniority and
requirements that topical retrieval does not see. `semantic_queries` and `bm25_queries` were
removed from the schema; extraction mean 51.0 s → 45.1 s (5 runs each, same resume).
One candidate, no held-out set. Playground only. *Current.*

**26 Nov — Remote jobs elsewhere in the country pass the location pre-filter.** At the
user's request. A city filter (Sydney) now also keeps a `remote` job based in another city
of the same country, or with no stated country; a remote job in another stated country is
still dropped. "Australia (Remote)" no longer reads as the city "au remote". Pre-filter
only (playground); the real search's `location_matches` still needs "Remote" in a
requested location to keep remote jobs elsewhere. Effect on labeled pools unmeasured. *Current.*

**26 Nov — Cross-board duplicate check before every description fetch.** At the user's
request. The 20 Nov LinkedIn-only check now runs before any board's description fetch
(SEEK in the rounds, checkpoint and retries included), so a card already kept from
another board costs no request. Same limit as before: two identical openings at one
employer and city, one per board, merge. Cards that arrive with text (Indeed, Google
Jobs, Adzuna) are not checked early. Fetches saved unmeasured. *Current.*

**26 Nov — Title-based seniority exclusion under Automatic measured, not enabled.**
Requested by the user. Replaying the existing early-career title rule before description
fetch on the 158-job pilot pool (82 labeled) would have dropped 15 of 27 strong matches
(56%) and 15 of 33 not-suitable jobs (45%); the 10-job pool lost none. Seniority under
Automatic stays a ranking step. Pilot labels only (tuning set), no held-out evaluation.
*Current.*

**25 Nov — Posting metadata extraction and skill fit removed from the playground.** At the
user's request. Pre-Retrieval › A is now only the hard pre-filter. The `/job-metadata` and
`/skill-fit` endpoints, `posting_metadata.py`, `skill_fit.py` and their tests are gone; real
searches never used them. Files already in `.cache/job_metadata/` are left on disk and are no
longer listed on the Settings page. Supersedes the 20 Nov metadata entry. *Current.*

**23 Nov — Leaner Chroma metadata with filter fields.** At the user's request.
`original_content` was dropped from metadata (it repeated title, company, location and
`job_description`) and is rebuilt on read; records indexed earlier keep theirs until they
age out. Added `seniority_level`, `min_years_exp`, `city`, `country`, `work_arrangement` and
`posted_at_ts`, all by rules with no model call, so `where` filters and later soft
penalties need no re-extraction. A `work_arrangement` string was chosen over an
`is_remote` bool so that unknown and hybrid stay distinct. City and country are two fields, so
a country-only filter works; the country is never guessed from the search's location. Changed metadata gives every
posting a new version ID once; vectors come from the embedding cache. No filter or ranking
uses the new fields yet, and their accuracy is unmeasured. *Current.*

**20 Nov — Hard 300 s collection time limit.** At the user's request. Unlike the old soft
deadline (removed 20 Oct), it also stops checkpoint description reads, background reads and
retry waits; read jobs are kept and unread cards are logged as dropped (`budget`, "time limit
reached"). `JOB_COLLECTION_MAX_SECONDS` (default 300, max 3600). Searches may keep fewer jobs
than before; effect on pool size unmeasured. *Current.*

**20 Nov — Structured posting metadata in the playground only.** At the user's request,
per [Job_ingestion_extract.md](prompts/Job_ingestion_extract.md). Kept out of real searches until
its `embed_text` is compared with the current cleaned description on labeled pools.
Deviations from the spec: no skill vocabulary yet (free snake_case IDs, `unmapped_skills`
empty); the model gives the closing date in local time and code converts it to UTC;
non-verbatim quotes are cleared with a warning, since models paraphrase quotes (26 Oct).
Its 10 seniority labels are not mapped to the profile's 5 career levels. *Superseded 25 Nov.*
Later the same day, after a posting saying only "substantial experience" came back as
5 years: a value whose quote is missing or not in the posting is cleared, not just its
quote, and a years requirement must quote a number. A seniority label must quote a level
word or a years figure; wording such as "substantial" or the salary gives `unknown`. *Superseded 25 Nov.*

**20 Nov — Retrieval fixes after a full-order check on a labeled pool.** At the user's
request. On a 309-job pool (27 relevant, 22 not relevant labels, mostly from shortlists, so
recall is flattered), every relevant job ranked inside the top 53; relevant and not relevant
were interleaved (AUC about 0.5), which is evaluation's job to separate. Turning on
`description_years` moved 6 relevant jobs to ranks 126-180, past Automatic's top-100 cut.
Changes: (1) under Automatic, the seniority step reorders *within* the evaluated top 100 and
never pushes a job out of it; a Top 15/50/100 the user picks keeps the old pull-up behavior.
(2) Ingestion merges the same job on two boards (company without legal suffix, title, city),
keeping the longer description; distinct links on one board never merge. (3) The playground
can switch the reranker per run. (4) `description_years` applies to any profile with known
years, not only early-career ones. An unbiased recall check from a random 40-job sample is
pending labels. *Current.*

**20 Nov — Experiment: years stated in the description move neutral titles down.** At
the user's request: on the labeled playground pool, two not-relevant jobs in the top 3
had neutral titles ("Software Engineer – …", "Full Stack LLM Engineer") but asked for
more years than the profile. The seniority step only reads years after an advanced
title. `RETRIEVAL_WEIGHTS` key `description_years` (**off by default**; playground step 2
toggles it) moves such postings down (not out) when the profile's years are known and
the stated minimum (ranges count their lower bound) exceeds them. Evaluation's
experience check is unchanged. Adopt only after comparing on labeled jobs. *Current.*

**20 Nov — Query experiments: skill-group cap, no catch-all, market-style HyDE ads.**
At the user's request, after reviewing playground queries: long skill groups (15+ unrelated
skills) embed as a centroid no posting resembles, "Other skills" is a leftovers bucket,
and HyDE ads described the candidate's projects instead of roles employers post. Three
`RETRIEVAL_WEIGHTS` keys, **off by default**, so real searches are unchanged:
`skill_group_size` (keep each group's N strongest skills), `catch_all_skills`, and
`hyde_style: "market"` (no candidate work in the prompt; still only resume skills). The
playground toggles them per run. Adopt only after comparing on labeled jobs. *Current.*

**20 Nov — LinkedIn descriptions are read in the background, with a cross-board
fallback.** At the user's request, to shorten long searches. LinkedIn job pages are read
one per 2 s in their own thread while card searching continues, so rounds no longer wait
on them; every LinkedIn card is still read before the search ends. A LinkedIn card is not
fetched when a kept posting from another board has the same company (legal suffixes
ignored), title and city; it is logged as a duplicate. Two identical openings at one
employer and city, one per board, would therefore merge (unmeasured). Because reads are
asynchronous, a LinkedIn description 429 may now block card searching a few pages later
than before. Speed gain unmeasured on a real search. *Current.*

**20 Nov — Default collector batches raised from 12 to 100, then set to 30.** At the
user's request, to collect as many jobs as possible; 100 made one search take about
460 s for 228 jobs, so the default became 30 the same day. 12 batches could be spent on first pages alone
(e.g. 2 boards × 3 roles × 2 locations). Streams still stop when they run dry; with no
time limit, searches can take much longer and use more paid SerpApi / Adzuna calls.
*Current.*

**19 Nov — Rate-limited and failed descriptions are retried before a search ends.**
At the user's request, so a search reads the complete set of collected postings.
Previously a LinkedIn 429 left every later card unread and they were dropped as
"no usable description". Now they wait for up to three retry passes (30 / 60 / 120 s),
and anything still unread is recorded with its real reason. This reverses the
description part of 20 Oct ("a 429 stops that board for the current collection").
Also: every playground stage reports its latency per named step, recorded locally
without LangSmith. *Current.*

**19 Nov — Local cross-encoder rerank before the shortlist.** Settings were fixed
before measuring: MiniLM-L6 cross-encoder, profile text as query, equal-weight RRF with
the hybrid order. On the one labeled pilot pool (158 jobs; 27 strong, 33 not suitable,
22 review excluded; both searches, seniority step applied), strong-above-unsuitable AUC
went 0.35 → 0.49 (+0.14, bootstrap 95% CI +0.04 to +0.25), top 25 per search held
5 → 7 strong and 13 → 6 not suitable, top 50 held 20 → 22 strong and 18 → 16 not
suitable. Rerank alone and weight 2 scored higher but were not chosen, to avoid tuning
on the pilot, which also designed the seniority rule. 53 of the 82 labels were jobs the
original search shortlisted. Pools of up to 200 are evaluated whole under Automatic, so
there it changes only the order. A random order with the same seniority step did as
well or better (AUC 0.68 after the seniority step, the rerank's level, vs 0.58 for
hybrid; 12.2 strong in the top 25 vs 7 reranked and 5 hybrid): on this all-on-topic
pool similarity ranks the most specialized, unsuitable postings highest, and the rerank
only brings the order back to random. Needs a held-out profile. `scripts/compare_reranker.py`
reproduces it. *Current.*

**Mid-Nov (after 12 Nov) — Tailored resume per job.** At the user's request, a job's Tailored
resume tab makes one Claude call that rewrites the uploaded resume for that
posting using only its facts; unverified skills and figures are flagged and unmet
requirements are listed apart. Layout follows a professional resume
guide in a single ATS-friendly column, and printing uses zero page margins so
browser headers don't appear. The guide's page footer was skipped because browser
header/footer handling makes it unreliable. *Current.*

**12 Nov — Labeled dataset from job actions.** Applied and Dismiss actions write
labels into `data/evaluation_datasets/` in the old review-dataset format, so
labels accumulate without a separate labeling tool. Location, salary and other
dismissals are preferences, not fit, so they get no fit label. Nothing was
backfilled. *Current.*

**12 Nov — `hyde` is the default query builder.** At the user's request. The pilot
replay showed no gain over `evidence` (within one strong match at each cut), so
this is not an accuracy-backed change and evaluation-manager review has not
happened. Tests pin `QUERY_BUILDER=evidence` so they make no live calls. *Current;
review pending ([ROADMAP.md](ROADMAP.md)).*

**Mid-Nov (after 12 Nov) — Retry progress, failure grouping, evidence list, verdict chips.**
Retries got their own counters instead of reusing search-wide ones; failures are
grouped by model and reason; the per-section evidence carousel was replaced by a
sorted, filterable list; one shared verdict chip style. *Current.*

**10 Nov — Automatic shortlist is the default.** Pools of ≤ 200 indexed jobs are
evaluated whole, larger ones keep the top 100. Motivation: on the pilot replay a
100-job shortlist still missed 8–10 of 27 strong matches. *Current.*

**9 Nov — Default shortlist 100 (was 50); HyDE builder added.** On the one labeled
pilot pool (158 jobs, 27 strong), every builder shortlisted 5–6 strong matches at
50 and 17–19 at 100, below a random order with the same seniority step (10.6 and
21.3). Similarity ranking didn't separate strong from unsuitable postings there,
so more of the judgment was left to evaluation. Superseded by Automatic on 10 Nov.

**4 Nov — Normalized query weights.** Roles get half a vote, soft skills none
(most postings ask for teamwork), skill groups weigh the average rather than the
sum of their skills, all weights sum to 1. Reason: soft skills, role titles and
long skill lists dominated retrieval. A model-generated query builder spec was
not built at the time, because retrieval only picks the shortlist and fit is judged
by evaluation (HyDE later covered the role part). *Current.*

**3 Nov — Evidence-weighted queries, `skills` builder, job-ad style sentences.**
Skills are weighted by the resume entries that show them (recency × entry type),
off-target skills are dropped, skill groups are searched as job-ad sentences, each
entry is its own experience query. `skills` was added for comparison so entry
domain words (for example HR records) stop pulling in that domain. Suggested target
roles may include title variants but stay user-edited suggestions; adjacent titles
are never added silently. *Current.*

**3 Nov — Google Jobs and Adzuna as boards; Glassdoor removed.** Google Jobs via
SerpApi is off by default because every page is a paid search, and doesn't serve
Australia or New Zealand. Adzuna is capped at 2 requests per search to protect the
free tier and returns snippets only. *Current.*

**2 Nov — Pipeline playground replaced review tooling.** At the user's request,
`/eval` became a per-stage playground (Upload, Ingestion, later Retrieval with
relevance marks), and review datasets, quick labeling, model-comparison
experiments, retrieval replay and their scripts were deleted. *Current.*

**2 Nov — LinkedIn descriptions via the app's own fetch.** JobSpy opened every job
on a results page back to back and LinkedIn answered with 429. The app now fetches
LinkedIn pages itself with a 2 s gap, the description cache and the budget. *Current.*

## October 2026

**30 Oct — Models decide the fit category.** Models return a category and no
numeric score (`model-decision-v1`); seniority rules become defaults a model can
set aside with a quoted reason. The code rubric is still computed but only stored
for comparison. Also: a requirement the resume doesn't mention is `not_met`
(it was `unknown`), which alone can't reject a job; evaluators receive the
original resume text. Reason: in the pilot, models almost never said strong match
and 1,048 mandatory verdicts were unknown because extraction had dropped the
resume's projects. Effect on strong-match rates not yet measured. *Category output
superseded 30 Nov by the 1–10 score; the rest is current.*

**29 Oct — Projects in the profile.** Projects are extracted and passed to
evaluators as skill evidence; they never add professional years. *Current.*

**28 Oct — Seniority uses stated years for profiles early-career only by years.**
Senior, lead, staff and principal titles hold such a profile back only when the
posting states more years than it has; graduate/entry/junior profiles and
director/head-of/chief titles keep the title rule. Evidence: in an 82-label pilot
(one profile, also used to design the rule) all 15 senior-titled good fits stated
no years; held-back good fits went 15 → 0, held-back unsuitable 15 → 11, held-back
pool 71 → 31 of 158. Needs held-out confirmation. *Current.*

**28 Oct — Ingestion drops recorded.** Each search records dropped postings by
stage and reason, to see whether good jobs are lost before retrieval. Observes
only. *Current.* (Requirement quotes survived job-text cleaning 1,853/1,872 times in
the pilot, so cleaning isn't the cause of retrieval misses.)

**27–28 Oct — Review datasets, experiments, quick labeling.** Built to measure
quality with human labels; AI-assisted labels were excluded from metrics so models
weren't measured against themselves. *Removed 2 Nov.*

**27 Oct — Dismissal reasons lower future ranking.** The user chose lower ranking
over exclusion, so a wrong preference can't hide a job. Matching is exact and
conservative; feedback never reaches models or the shared index. *Current.*

**27 Oct — Results page state kept across job details; Status column in table.**
*Current.*

**26 Oct — Requirement quotes copied by code from line ranges** (policy v4–v5).
Prompt fixes didn't stop the model from paraphrasing quotes, so it now picks line
ranges and the backend copies the text. OpenAI calls use `strict=True` JSON
schemas because the SDK default was non-strict. Unsupported section labels are
cleared instead of failing. Retries get field-specific feedback. *Current.*

**26 Oct — Launcher no longer opens a browser tab.** *Current.*

**23 Oct — Evaluation streaming telemetry; action race fixes.** Token usage, TTFT
and TPOT recorded on model spans when tracing is on. A stale sync response could
revert Applied/Saved during evaluation; confirmed writes now bump the edit
version. Menu clicks survive focus loss. *Current.*

**22 Oct — Shared requirement extraction.** Requirements are extracted once without
the resume, so all three models answer the same questions and denominators match.
No fallback to per-model extraction on failure. *Current.*

**22 Oct — Gemini: no proactive pacing; back to Argon.** Gemini was briefly reverted
to 3.6 Flash after rate-limit failures, then restored to Argon at the user's
request; RPM pacing defaults to off, backoff still applies. *Current.*

**22 Oct — Requirement evidence UI simplified.** Model feedback cards removed;
evidence grouped by posting section. *Superseded 12 Nov by the evidence list.*

**21 Oct — Stronger evaluation tier, low reasoning, GPT timeout 180 s.** At the
user's request GPT moved to `gpt-6.1-sol` and Gemini to `gemini-4-argon` beside
Claude Sonnet 5.5, with low reasoning/thinking to cut latency. GPT's timeout went
60 → 180 s after timeouts. Model and reasoning settings are part of the
assessment cache key. Quality and latency effects unmeasured. *Current.*

**21 Oct — Optional LangSmith stage tracing.** Counts-only: payloads, prompts and
text never leave the app. Child spans repeat `parent_run_id` on update (the SDK
otherwise cleared it). *Current.*

**20 Oct — Adaptive collection replaced fixed per-board quotas.** One shared budget
across boards, visit-all-first, yield-based expansion, early filtering. The soft
deadline was 120 s then, later 240 s; it is 180 s now (20 Nov, to try a shorter
search; collected descriptions are still read after it). The 150 eligible-candidate
cap was removed the same day: every read, eligible job is kept, so the pool is bounded
by batches and time. Pools over 200 send only the top 100 to evaluation. Later the
same day the time limit and the waiting-cards early stop were removed too: every one
of the 12 batches runs, so total time depends on the boards. *Current, except the
time limit: a hard 300 s limit returned 20 Nov.*

**20 Oct — JobSpy `fetch_description=True`; no timed cooldown.** At the user's
request. A 429 stops that board for the current collection only, so a manual retry
can start immediately. Retry scraping reruns failed boards in place. *Current,
except LinkedIn descriptions (2 Nov); description 429s are now retried (19 Nov).*

**19 Oct — Shared title screening and description cache for JobSpy boards.** Cuts
detail requests; may drop relevant jobs with unusual titles (unmeasured). *Current.*

**17 Oct — Review findings addressed.** Partial agreement shown with a provisional
average; contextual work-type and title-boundary seniority matching replaced
substring checks; fixed per-group retrieval weights; one combined upload request;
private 7-day assessment cache and per-provider waves of 15; job actions persist
with the saved profile. *Current (missing evidence later changed on 30 Oct).*

**15 Oct — Collection cache and shared posting index.** Identical searches reuse
results for 15 minutes; postings are indexed once and versioned, with per-search
scopes. HNSW `ef_search` raised 100 → 500 after a filtered synthetic benchmark
gave 92% ANN recall@20 at 100 and 100% at 500 (98.33% on a separate seed). Warm
retrieval ~3.3× faster on synthetic data. *Current.*

**13–14 Oct — Code organization.** Routes moved to `backend/routers/`, schemas to
`backend/schemas/`; import-only compatibility wrappers removed; upload waits for
extraction instead of returning a placeholder ID. *Current.*

**7–8 Oct — Workflow foundations.** Three providers run concurrently and the
shortlist is published as pending rows; profiles auto-save after a search;
automatic early-career seniority ordering; Best match default sort; Find more jobs
appends to the same run, and a changed profile in a run with assessments is
rejected rather than mixed. *Current.*

## Proposals not adopted

| Proposal | Decision |
| --- | --- |
| Cheap model rejects first, strong model assesses survivors | No. An early false rejection permanently loses recall. Would need shadow-mode false-negative measurement first. |
| Pre-retrieval facts extractor (salary, work type) as a hard filter | Not yet. Adds a call per posting; needs accuracy and cost measurement; only source-verified facts could filter. |
| Explicit provider prompt-cache controls | No. Providers differ in eligibility and pricing; savings unverified. A stable prompt prefix allows automatic caching. |
| Stop after N matches or a budget | No. Would hide errors behind uncalibrated "strong" predictions. |
| Replace Chroma with NumPy | No. Doesn't improve relevance; Chroma keeps persistence and recovery. |
| Silent adjacent-title expansion | No. Selected roles are the user's scope; suggestions are editable instead. |
| Live link / ghost-job checks | Not built. HTTP 200 doesn't prove a vacancy; login walls and bot checks interfere. |
| Model-generated query builder (Nov spec) | Partly built: HyDE role ads. Job-side skill extraction is on the roadmap. |
