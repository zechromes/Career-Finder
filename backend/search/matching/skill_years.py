"""Years per skill: what a posting requires, what the resume shows, and the two Playground rules.

Rules only, no model call, no skill or alias lists, so it works for any field. A phrase the
regex misses is unknown, never a gap.
"""

import re
from datetime import date

# A number of years: "5 years", "3+ yrs", "2-4 years'" (the first number is kept).
_YEARS = r"(?P<n>\d{1,2})\s*\+?\s*(?:(?:-|–|to)\s*\d{1,2}\s*\+?\s*)?(?:years?|yrs)['’]?"
# A dot inside a word ("Node.js") is part of the phrase; a sentence-ending one is not.
_PHRASE = r"(?P<phrase>(?:[^.;:\n()!?]|\.(?=\w)){2,80})"
# "5 years of X", "3 years' professional experience with X and Y".
_FORWARD = re.compile(
    _YEARS
    + r"(?:\s+of)?(?:\s+(?:professional|commercial|hands-on|relevant|practical|proven|"
    r"demonstrated|industry|working|direct|paid|solid|strong))*(?:\s+(?:experience|exp))?"
    r"\s+(?:in|with|of|using|doing|as)\s+" + _PHRASE,
    re.I,
)
# "X: 2+ years" on its own line or bullet.
_BACKWARD = re.compile(r"(?m)^[^\S\n]*[•*\-–]?[^\S\n]*(?P<phrase>[^\W\d][^:\n]{1,40}?)[^\S\n]*:[^\S\n]*" + _YEARS, re.I)
# Words where a skill phrase ends ("Python is preferred" -> "Python").
_CUT = re.compile(
    r"\b(?:is|are|was|be|to|that|which|who|preferred|required|desirable|essential|ideally|"
    r"including|such as|e\.?g|plus|would|will|within|in|at|for|on|from|or equivalent|or similar)\b",
    re.I,
)
# Separators between several skills in one phrase ("Python, SQL and Airflow").
_SPLIT = re.compile(r",|/|&|\band\b|\bor\b", re.I)
# Grammar, not skills: "a similar role", "the industry", "experience".
_ARTICLES = {"a", "an", "the"}
_GENERIC = {"role", "roles", "position", "positions", "industry", "field", "environment",
            "setting", "capacity", "sector"}
_EXPERIENCE = {"experience", "exp"}
_VAGUE_START = {"similar", "related", "relevant", "equivalent", "comparable"}


def normalize(text):
    """Lower-case words without punctuation or a leading "a"/"an"/"the"."""
    words = re.sub(r"[^\w+#]+", " ", str(text or "").casefold()).split()
    while words and words[0] in _ARTICLES:
        words = words[1:]
    return " ".join(words)


def _skills(phrase):
    """The skill names in a phrase: cut at the first stop word, split at commas/"and",
    and keep pieces of 1-4 words that aren't vague ("a similar role")."""
    for item in _SPLIT.split(_CUT.split(phrase, maxsplit=1)[0]):
        # "retail sales experience" names "retail sales".
        words = [word for word in normalize(item).split() if word not in _EXPERIENCE]
        if 0 < len(words) <= 4 and words[0] not in _VAGUE_START and not _GENERIC & set(words):
            yield " ".join(words)


# shortcut: regex only, so years phrased unusually are missed; move to LLM extraction if the
# Playground's "skill years found in N of M jobs" stays low.
def posting_skill_years(text):
    """{normalized phrase: required years}, the largest when a phrase repeats; 20 years max."""
    found = {}
    text = str(text or "")
    for pattern in (_FORWARD, _BACKWARD):
        for match in pattern.finditer(text):
            years = int(match["n"])
            # "a company with 15 years of history": company age, unless it says experience.
            tenure = re.search(r"\b(?:with|over|for|since|nearly|almost)\s*$", text[max(0, match.start() - 12):match.start()], re.I)
            if years > 20 or (tenure and not re.search(r"\bexp", match[0], re.I)):
                continue
            for skill in _skills(match["phrase"]):
                found[skill] = max(years, found.get(skill, 0))
    return found


def _month(value):
    """"2023-04" as a month count (year x 12 + month), so ranges can be subtracted; else None."""
    match = re.fullmatch(r"(\d{4})-(\d{2})", str(value or "").strip())
    return int(match[1]) * 12 + int(match[2]) - 1 if match and 1 <= int(match[2]) <= 12 else None


def candidate_skill_years(profile, today=None):
    """{normalized skill: (kind, years)}. kind is "dated" (years from merged month ranges),
    "undated" (evidence without a full date range, or education) or "listed" (a skills-section
    entry with no evidence)."""
    today = today or date.today()
    months, evidenced = {}, set()
    for item in (profile or {}).get("entry_evidence") or []:
        start = _month(item.get("start"))
        end = (today.year * 12 + today.month - 1 if str(item.get("end")).strip().lower() == "present"
               else _month(item.get("end")))
        dated = item.get("type") != "education" and start is not None and end is not None and end >= start
        for skill in map(normalize, (item.get("hard_skills") or []) + (item.get("soft_skills") or [])):
            if not skill:
                continue
            evidenced.add(skill)
            if dated:
                # A set of months, so overlapping entries count once.
                months.setdefault(skill, set()).update(range(start, end + 1))
    # Strongest kind wins: dated, then undated evidence, then a skills-list entry.
    years = {skill: ("dated", len(span) / 12) for skill, span in months.items()}
    years.update({skill: ("undated", None) for skill in evidenced - years.keys()})
    for skill in map(normalize, ((profile or {}).get("tech_skills") or []) + ((profile or {}).get("soft_skills") or [])):
        if skill:
            years.setdefault(skill, ("listed", None))
    return years


# How strong each kind of evidence is, for picking the best match.
_RANK = {"dated": 2, "undated": 1, "listed": 0}


def skill_matches(required, candidate):
    """One {skill, required, kind, years} per required phrase. A resume skill matches when one
    side's words contain the other's ("react js" and "React"); the strongest evidence wins."""
    def words(text):
        # Plural-insensitive, so "stakeholders" matches "Stakeholder Management".
        return {w[:-1] if len(w) > 3 and w.endswith("s") else w for w in text.split()}

    rows = []
    for skill, needed in required.items():
        mine, best = words(skill), None
        for name, (kind, years) in candidate.items():
            other = words(name)
            if (mine <= other or other <= mine) and (
                best is None or (_RANK[kind], years or 0) > (_RANK[best[0]], best[1] or 0)
            ):
                best = (kind, years)
        kind, years = best or ("none", None)
        rows.append(dict(skill=skill, required=needed, kind=kind, years=years))
    return rows


def years_step(gap):
    """The years table shared by the overall and per-skill penalties."""
    return 1.0 if gap <= 0 else 0.55 if gap <= 1 else 0.20 if gap <= 3 else 0.10


def skill_penalty(matches):
    """Lowest per-skill step with a one-year stretch; None when the posting states no skill years."""
    if not matches:
        return None
    # Years counted per kind: real years if dated, 0.5 if undated or listed, 0 if missing.
    return min(
        years_step(m["required"] - ((m["years"] if m["kind"] == "dated" else 0.0 if m["kind"] == "none" else 0.5) + 1))
        for m in matches
    )


def _coverage(match):
    """How fully one required skill is covered, 0-1."""
    if match["kind"] == "dated":
        # Meeting the requirement is full credit; never below undated evidence.
        return max(0.25, min(1.0, match["years"] / match["required"])) if match["required"] else 1.0
    return {"undated": 0.25, "listed": 0.1}.get(match["kind"], 0.0)


def skill_adjustment(matches):
    """Added to the final score: +0.1 when every skill's years are met, -0.1 with none."""
    if not matches:
        return 0.0
    return 0.2 * (sum(map(_coverage, matches)) / len(matches) - 0.5)


# Sentence breaks, and any mention of a number of years.
_SENTENCE = re.compile(r"(?<=[.!?])\s+|\n+")
_ANY_YEARS = re.compile(_YEARS, re.I)


def years_sentences(text, limit=6):
    """Posting sentences stating a number of years, for display; up to 300 characters each."""
    found = [s.strip() for s in _SENTENCE.split(str(text or "")) if _ANY_YEARS.search(s)]
    return [s if len(s) <= 300 else s[:299] + "…" for s in found[:limit]]
