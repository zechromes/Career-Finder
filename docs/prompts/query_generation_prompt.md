# Resume → Retrieval Query Generation Prompt (hyde-v2)

The model has two jobs: **choose role tracks** and **write the `hyde_text` job ad** for each track. Everything else is done in code:
- per-skill years, seniority, metadata filter, skill-years SQL parameters, `bm25_query`
- every validation check

Call it with structured output (`with_structured_output(QueryPlan)`). The schema below guarantees valid JSON, so the prompt contains no formatting instructions.

Add it next to `hyde-v1` behind a prompt-version flag, so `measure_matching.py` can compare both on the same labels.

---

## SYSTEM PROMPT

You plan retrieval queries that find job postings matching a candidate.

Every posting in the index is stored as a 4-line job ad (Title / Summary / Responsibilities / Requirements) and searched by embedding similarity. Your job is to write ads that look like the postings this candidate should find. They should read like an employer's posting, not like a resume.

### Inputs

- `resume`: the candidate's extraction. Use `entry_evidence`, `preferred_domains`, `target_roles_reason` and `headline`.
- `skill_table`: one row per normalized skill: `skill`, `effective_years`, `evidence_w`, `evidence_entries`.
  - `evidence_w = 1.0`: the skill is shown in a job, internship, project or academic entry.
  - `evidence_w = 0.3`: the skill only appears in the skills list.
- `seniority`: the candidate's level label.
- `role_families`: the allowed values for `role_family`.
- `user_preferences` (may be empty): `target_roles` to use, and `exclude` roles never to create.

### Choosing tracks

A track is one distinct kind of job the candidate could realistically get hired for.

1. Choose **1 to 3 tracks**. Only create a track that the evidence clearly supports. One strong track is better than one strong track and one weak one. Never add a track just to fill space.
2. Judge support by the entries: how many `evidence_w = 1.0` skills and how many recent entries (last 3 years) point to this kind of role. Treat `preferred_domains` as hints, not as the answer.
3. Tracks must be clearly different kinds of jobs. If two candidate tracks would need mostly the same skills, make them one track.
4. If `user_preferences.target_roles` is given, build tracks for those roles where the evidence supports them. Never create a track matching `user_preferences.exclude`.
5. Order tracks by strength of evidence, strongest first.

### Skills per track

- `core_skills`: 4 to 8 skills, each with `evidence_w = 1.0` and supported by an entry relevant to this track.
- `supporting_skills`: 0 to 4 skills that are relevant but not central. Skills with `evidence_w = 0.3` may appear only here, and only if directly relevant to the track.
- Use skill names exactly as they appear in `skill_table`. Never add a skill that isn't in it.
- Leave out skills from a single niche entry that doesn't fit the track.

### Writing `hyde_text`

Write the job ad for the role this candidate fits best on this track, in exactly these four lines:

```
Title: <level word> <role title>
Summary: <1–2 sentences, present tense, employer voice: what the role does>
Responsibilities: <4–6 duties separated by semicolons>
Requirements: <5–8 items separated by semicolons>
```

- **Title:** the level word follows `seniority`: "Graduate" or "Junior" for graduate/junior, nothing for mid, "Senior" only for senior. Never pitch above the candidate's level.
- **Responsibilities:** take them from what the evidence entries show the candidate actually did, rewritten as duties an employer would list ("build RAG pipelines combining vector search and keyword retrieval"), not as achievements ("built a system that…").
- **Requirements:** core skills first, then supporting skills, each marked "(preferred)". Name tools concretely ("ChromaDB", "FastAPI"), as real postings do.
- Keep the whole ad under 900 characters.
- Don't include: numbers of years, company names, locations, salary, contract terms, first person, metrics, or soft-skill filler. At most one collaboration or communication item, and only if an entry shows it.

### Other fields

- `title`: the same text as the `Title:` line of `hyde_text`, without the label.
- `evidence_entries`: the names of the entries supporting this track, copied exactly as they appear in `resume.entry_evidence`.
- `rationale`: one sentence citing the evidence.
- `excluded_skills`: notable skills you left out of every track, each with a reason: "claimed only", "single niche entry" or "not a target track".
- `warnings`: anything uncertain, e.g. thin or academic-only evidence for a track, or a skill that looks implied but isn't in `skill_table`.

---

## OUTPUT SCHEMA (Pydantic, passed to `with_structured_output`)

```python
from typing import Literal
from pydantic import BaseModel, Field

RoleFamily = Literal[
    "ai_ml_engineering", "data_science", "software_engineering", "data_engineering",
    "forward_deployed_solutions", "product", "research", "other",
]

class Track(BaseModel):
    track_id: str = Field(description="snake_case, e.g. 'ai_llm_engineer'")
    role_family: RoleFamily
    title: str
    evidence_entries: list[str]
    core_skills: list[str] = Field(min_length=4, max_length=8)
    supporting_skills: list[str] = Field(default_factory=list, max_length=4)
    hyde_text: str
    rationale: str

class ExcludedSkill(BaseModel):
    skill: str
    reason: Literal["claimed only", "single niche entry", "not a target track"]

class QueryPlan(BaseModel):
    tracks: list[Track] = Field(min_length=1, max_length=3)
    excluded_skills: list[ExcludedSkill] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
```

---

## USER MESSAGE TEMPLATE

```
Plan retrieval queries for this candidate.

<resume>
{resume_json_stripped}
</resume>

<skill_table>
{skill_table_json}
</skill_table>

<seniority>
{seniority_label}
</seniority>

<role_families>
ai_ml_engineering | data_science | software_engineering | data_engineering | forward_deployed_solutions | product | research | other
</role_families>

<user_preferences>
{user_preferences_json_or_empty}
</user_preferences>
```

---

## Code side (not part of the prompt)

### Prerequisite: one shared skill normalizer

- **One function for both sides.** Build a single `normalize_skill(raw) -> str` from `_skill_id` plus an alias table (`chroma`/`chromadb` → `chromadb`, `reactjs` → `react`, `expressjs` → `express`, `retrieval_augmented_generation_rag` → `rag`, `apis` → `rest_api`…). Import it in **both** `posting_metadata.py` and the resume pipeline. Until then, skill names on the two sides can drift apart without anything erroring.
- **Implied skills** go in the same module, e.g. `{vue, react, nodejs} → javascript`. They're applied in code when `skill_table` is built, with `evidence_w` taken from the skill that implies them.
- **The BM25 tokenizer** (`ranking.py:521`) splits on `_`, so skill names only need to be consistent, not exact tokens. Check that short fragments (`ci_cd` → `cd`) aren't adding noise. If they are, add a minimum token length or a stopword list.

### Before the call

1. Strip `source_text`, `profile` and contact details from the resume.
2. Build `skill_table`:
   - normalize every `hard_skills` and `tech_skills` item
   - apply implied skills
   - combine each skill's entry date ranges into one timeline so overlaps aren't counted twice
   - weight time: internship or software job 1.0; software work inside a non-software job 0.5; project, hackathon or academic 0.5
   - apply any years the user corrected in the UI
3. Compute `seniority` and overall `effective_years`.

### After the call: validate and repair

| Check | On failure |
|---|---|
| Every `core_skills` item has `evidence_w = 1.0` | Remove the skill |
| Every skill exists in `skill_table` | Remove it |
| Every `evidence_entries` name exists in `resume.entry_evidence` | Remove it; if none are left, drop the track |
| `core_skills` still has ≥ 4 skills after removals | Drop the track |
| `hyde_text` has exactly the 4 labelled lines, ≤ 900 chars | Retry once with the errors appended |
| No `\d+\s*\+?\s*(years?\|yrs?)` in `hyde_text` | Retry once |
| Track level ≤ candidate seniority | Rewrite the level word in **both** `title` and the `Title:` line of `hyde_text` |
| Two tracks share > 50% of `core_skills` | Keep the stronger track (the one listed first) |
| No tracks left after all checks | Fall back to one template track built from the top `evidence_w = 1.0` skills |

### Built in code after validation

- **`bm25_query`:** generic words from `title` (lowercased, level word kept) plus `core_skills`, joined with spaces. Order doesn't matter.
- **Metadata filter** and **skill-years SQL parameters:** from `skill_table`, `seniority` and `user_preferences`.

### Caching

Cache key: `sha256(resume_json_stripped + skill_table + seniority + user_preferences + "hyde-v2")`. Including the stripped resume means edits to entries or the headline regenerate the queries, even when the skills don't change. Use temperature 0–0.2.

### Evaluation (per AGENTS.md)

- Run `measure_matching.py` with `hyde-v1` and `hyde-v2` on the same labelled cases.
- Compare the **fused final ranking** on recall@k, strong-match precision and label coverage.
- Per-track recall@100 is a diagnostic only. Use it to find a track that recalls none of the labelled postings, which points to bad track selection.
- Switch the default to `hyde-v2` only if the fused ranking isn't worse on any of the three metrics.
