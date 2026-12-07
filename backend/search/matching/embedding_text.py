"""Focused retrieval text; original evidence remains available for evaluation."""

import re
from html import unescape


# Current roles sort first, then the latest year an entry mentions; 0 when undated.
def entry_year(entry):
    """The year to sort a work-history line by: 9999 for current roles, else its latest year."""
    if re.search(r"\b(present|current|now)\b", entry, re.I):
        return 9999
    years = re.findall(r"\b(?:19|20)\d{2}\b", entry)
    return max(map(int, years), default=0)


# Build focused candidate text for retrieval without embedding unrelated resume details.
def profile_embedding_text(profile):
    """Headline, summary, the 3 most recent roles, skills and domains, one "Label: value"
    line each; empty fields are left out."""
    data = profile if isinstance(profile, dict) else profile.model_dump()
    history = list(data.get("work_history") or [])

    # Stable ordering retains resume order for ties/undated roles. Limit older
    # history rather than claiming we can determine relevance from titles alone.
    recent = sorted(history, key=entry_year, reverse=True)[:3]
    fields = [
        ("Headline", data.get("headline")),
        ("Summary", data.get("profile")),
        ("Recent work", "\n".join(recent)),
        ("Technical skills", ", ".join(data.get("tech_skills") or [])),
        ("Preferred domains", ", ".join(data.get("preferred_domains") or [])),
    ]
    return "\n".join(
        f"{label}: {value.strip()}"
        for label, value in fields
        if value and value.strip()
    )


# Heading patterns separate retrieval noise from requirement-bearing sections.
_NOISE = re.compile(
    r"^(?:about (?:us|the company|our company)|the company|who we are|our (?:company|story|mission|values|culture)|"
    r"(?:perks (?:and|&) )?benefits|perks|what we offer(?: you)?|what(?:['’]s| is)? on offer|"
    r"what you(?:['’]ll| will) get|why (?:join|work (?:with|for|at)) .+|life at .+|"
    r"compensation(?: (?:and|&) benefits)?|equal (?:employment )?opportunity(?: employer)?|"
    r"diversity(?:,? equity)?(?: (?:and|&) inclusion)?|belonging)$",
    re.I,
)
# Footers run to the end of the posting; only a recognised section heading resumes.
_FOOTER = re.compile(
    r"^(?:how to apply|application (?:process|instructions)|"
    r"privacy(?: notice| policy)?|legal(?: notice| disclaimer)?)$",
    re.I,
)
# A bullet-point line.
_BULLET = re.compile(r"^[•*\-–]\s")
# Headings of the useful sections (duties, requirements, skills…), which are kept.
_KEEP = re.compile(
    r"^(?:(?:key |main |your )?(?:responsibilities|duties)|(?:job |role )?requirements|"
    r"(?:required |preferred |minimum )?qualifications|(?:technical |required |preferred )?skills|"
    r"(?:about (?:the )?|the )(?:role|position|opportunity)|job description|what you(?:['’]ll| will) (?:do|bring)|"
    r"what we(?:['’]re| are) looking for|experience|education)$",
    re.I,
)


# Remove low-value posting boilerplate before semantic indexing.
def clean_job_description(description):
    """The posting's useful lines, with "about us", benefits, legal and how-to-apply
    sections removed."""
    # Step 1: HTML to plain lines, remembering which were list items or headings.
    text = str(description or "")
    text = re.sub(r"<(script|style)\b[^>]*>.*?</\1>", "", text, flags=re.I | re.S)
    # \0 marks HTML list items and \1 heading/bold markup; both are removed before keeping.
    text = re.sub(r"<li\b[^>]*>", "\n\0", text, flags=re.I)
    text = re.sub(r"<(?:h[1-6]|strong|b)\b[^>]*>", "\1", text, flags=re.I)
    text = re.sub(
        r"</?(?:p|div|h[1-6]|li|ul|ol|br|section)\b[^>]*>", "\n", text, flags=re.I
    )
    text = unescape(re.sub(r"<[^>]+>", "", text))
    # Step 2: walk the lines. A heading decides whether the lines after it are kept.
    kept = []
    skipping = None  # "section" until the next heading, "footer" until a _KEEP heading
    for raw in text.splitlines():
        line = re.sub(r"\s+", " ", raw).strip()
        bullet = line.startswith("\0") or _BULLET.match(line)
        marked = line.startswith(("\1", "#", "**")) or line.endswith(":")
        line = line.replace("\0", "").replace("\1", "").strip()
        if not line:
            continue
        # Treat the text before a colon as a possible heading ("Requirements: Python").
        heading, separator, remainder = line.partition(":")
        heading = heading.strip(" #*•-–\t?!")
        if _FOOTER.fullmatch(heading):
            skipping = "footer"
            continue
        if _NOISE.fullmatch(heading):
            skipping = "section"
            continue
        if _KEEP.fullmatch(heading):
            skipping = None
            if separator and remainder.strip():
                kept.append(remainder.strip())
            continue
        # An unrecognised heading ends a noise section, so unfamiliar sections are kept.
        # shortcut: needs heading markup (HTML, markdown, trailing colon); an unmarked
        # plain-text heading after a noise section stays dropped.
        if (
            skipping == "section"
            and marked
            and not bullet
            and len(line.split()) <= 5
            and not re.search(r"[.,;!?]", line.rstrip(":?! "))
        ):
            skipping = None
        if not skipping:
            # Remove common standalone application/legal boilerplate only.
            if re.match(
                r"^(?:we are an equal opportunity employer|all qualified applicants will receive|to apply[, :]|apply now\b)",
                line,
                re.I,
            ):
                continue
            kept.append(line)
    return "\n".join(kept)


# Combine posting identity and focused requirements for job embeddings.
def job_embedding_text(job):
    """The title plus the cleaned description: the text a job is embedded as."""
    return f"Job title: {job.get('title') or ''}\nResponsibilities and requirements:\n{clean_job_description(job.get('description'))}".strip()
