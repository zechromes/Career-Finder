# Per-skill years in Post-Retrieval (Playground option)

## Why

The seniority multiplier compares the posting's single largest "N years" figure with the
candidate's overall relevant years. A posting asking for 5 years of one skill passes a
candidate with 1 relevant year of something else. Compare years per skill instead, and try
two ways of using the gap, side by side in the Playground, against labeled jobs.

## Goals / non-goals

- Goal: a Playground "Years rule" choice: `skill score` (default, replaces today's formula),
  `skill penalty`, and `overall` (today's rule, kept as the baseline for comparison). The level multiplier is unchanged in every mode.
- Goal: works for any field (nursing, trades, sales, tech). No hard-coded skill or alias lists.
- Non-goal: real searches. Playground only until labeled comparisons justify it.
- Non-goal: LLM extraction (option B), kept as the upgrade if regex coverage is poor.
- Anti-goal: an invented requirement. A regex miss means "unknown", never a gap.

## Approaches (chosen: A)

- **A. Regex at index time (chosen):** free, deterministic, misses unusual wording; coverage shown per run.
- B. LLM over the rerank pool: catches more wording, ~100 live calls per run, failure handling needed.
- C. LLM at ingestion: complete, but one call per indexed posting.

## Design

**Job side (index time).** `vector_record` stores `skill_years: {phrase: years}` next to
`min_years_exp`. Patterns are generic: "N(+) years (of|in|with) <phrase>",
"<phrase>: N+ years", "N years' experience (in|with) <phrase> (and|,) <phrase>". The phrase is
whatever the posting names (for example "aged care", "forklift operation", "Python"),
normalized: casefolded, punctuation replaced by spaces, whitespace collapsed. Cap 20 years,
as today.

**Resume side (at scoring).** For each skill in any `entry_evidence` item's hard or soft
skills: job, internship, project, certificate and other entries count, as requested.
- Dated entries (start, and end or "present"): merged month ranges, counted once per skill.
- Undated entries: "evidence, no duration" (a fixed score, below).
- Listed in `tech_skills` or `soft_skills` with no entry evidence: "listed only" (a minimum score).
- Education entries: undated evidence only. Their duration is not counted (my call: a
  degree would otherwise give every listed skill 3-4 years).

**Matching (generic).** A job phrase matches a resume skill when one's word tokens contain
the other's (for example "react js" contains "react", "aged care" matches "Aged Care").

**Mode `skill penalty`.** For each job skill: candidate years `c` (0 when there's no
evidence; 0.5 for no-duration evidence or listed-only), then today's years table against
`gap = required - (c + 1)`. The years multiplier is the lowest across the job's skills. A job with no
skill years falls back to the overall rule, so a regex miss doesn't lose today's signal.
`seniority = min(level, years)` as now.

**Mode `skill score`.** The years multiplier is 1.0. For each job skill, coverage is:
dated `max(0.25, min(1, c / required))` (meeting or exceeding the requirement is 1.0; a
shortfall lowers it in proportion, never below undated evidence), no duration 0.25, listed only 0.1, none 0. `skill_score`
is the mean. `final = rerank × level + 0.2 × (skill_score − 0.5)`, so a full match adds 0.1,
a total miss subtracts 0.1, and a job with no skill years gets 0. Untuned, like the other
multipliers.

**UI.** The ranked-job line shows the mode's figures, for example
`skill python 5y (you 1y), aged care 2y (you 3y)`, and the run summary shows
"skill years found in N of M jobs".

**Checks.** Unit tests for the extractor on non-tech and tech phrasing, the resume years
merge (overlap, present, undated, listed-only), both modes and the fallback. Playground API
test. Then a before/after comparison on labeled jobs by the user.

## Flagged

- Counting project and certificate durations as skill years goes beyond the project rule
  that projects don't count as professional years. It applies to per-skill evidence in this
  Playground option only, at the user's request; overall years are unchanged.

## Left to the builder

Exact regex wording, field names, UI placement next to the Seniority toggle.
