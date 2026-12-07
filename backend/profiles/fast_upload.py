"""Fast resume intake (playground): code splits sections, the model reads each section
in parallel with the structured intake's rules, and one more call fills the fields that
need the whole resume. The parts form the same StructuredResume the structured call
returns. Falls back to the structured call when sections aren't found.
"""

import re
from concurrent.futures import ThreadPoolExecutor

from pydantic import ValidationError

from backend.observability import stage, submit
from backend.profiles import extraction, structured_upload, upload
from backend.schemas.resume import (
    StructuredContext,
    StructuredJudgment,
    StructuredResume,
    StructuredSection,
)

# Words a heading line may consist of; the first matching group sets the section kind.
KINDS = [
    ("experience", {"experience", "employment", "internships", "internship", "work history", "career history"}),
    ("education", {"education", "qualifications", "academic background"}),
    ("skills", {"skills", "technologies", "tools", "competencies", "tech stack", "stack"}),
    ("summary", {"summary", "profile", "objective", "about", "about me"}),
    ("other", {
        "projects", "project", "certifications", "certificates", "certification", "awards",
        "publications", "volunteering", "volunteer", "leadership", "languages", "interests",
        "research", "achievements", "courses", "coursework", "activities", "hackathons",
        "references", "honours", "honors", "extracurricular", "training", "licenses",
    }),
]
# Words that may sit next to a section word in a heading ("Key Skills", "Work History")
# without making the line something other than a heading.
FILLER = {
    "and", "of", "my", "key", "core", "relevant", "professional", "technical", "other",
    "additional", "selected", "personal", "academic", "work", "career", "&", "history",
}


def _singular(phrase):
    # "Experiences" and "Language" are headings as much as "Experience" and "Languages".
    return " ".join(w[:-1] if w.endswith("s") and len(w) > 4 else w for w in phrase.split())


# KINDS with every name made singular, to match headings made singular the same way.
_KINDS = [(kind, {_singular(name) for name in names}) for kind, names in KINDS]


def heading_kind(line):
    """The section kind if `line` looks like a heading, else None."""
    text = line.strip().rstrip(":").strip()
    # Headings are short, don't end like a sentence, and hold no digits, emails or "|"
    # (those mark dates, contact lines and job lines).
    if not text or len(text) > 40 or text.endswith(".") or re.search(r"\d|@|\|", text):
        return None
    # Compare by lower-case, singular words only.
    words = _singular(" ".join(re.findall(r"[a-z&]+", text.lower()))).split()
    if not words or len(words) > 5:
        return None
    phrase = " ".join(words)
    # A heading is an exact section name, or section words plus filler words only.
    for kind, names in _KINDS:
        if phrase in names or (
            any(word in names for word in words)
            and all(word in names or word in FILLER for word in words)
        ):
            return kind
    return None


@stage("resume.fast.split")
def split_sections(text):
    """[(heading, kind, body)] in resume order; text before the first heading is skipped."""
    sections, current = [], None
    # Each heading starts a new section; the lines after it are that section's body.
    for line in text.splitlines():
        kind = heading_kind(line)
        if kind:
            current = [line.strip().rstrip(":").strip(), kind, []]
            sections.append(current)
        elif current is not None:
            current[2].append(line)
    return [(heading, kind, "\n".join(body).strip()) for heading, kind, body in sections]


@stage("resume.fast.section")
def read_section(model, heading, body):
    """One model call that reads the entries (jobs, degrees, certificates…) of one section."""
    return extraction.structured_output(
        model,
        StructuredSection,
        structured_upload.system_prompt()
        + f"\n\n### THIS CALL\nYou are given one section of the resume, headed '{heading}'. "
        "Return only the evidence, education, certifications and languages entries it holds, "
        "in resume order. Other calls fill the remaining fields.",
        f"<resume_section>\n{body}\n</resume_section>",
    )


@stage("resume.fast.judgment")
def judge(model, text):
    """One model call over the whole resume for the fields no single section can answer."""
    return extraction.structured_output(
        model,
        StructuredJudgment,
        structured_upload.system_prompt()
        + "\n\n### THIS CALL\nReturn only candidate_id, name, filters, retrieval, "
        "profile_summary and experience_caveats. Another call reads the evidence, education, "
        "certifications and languages entries.",
        structured_upload.user_prompt(text),
    )


@stage("resume.fast")
def extract(text, model=None):
    """(profile, structured JSON, how it was read), like structured_upload.extract."""
    model = model or upload.upload_model_id()
    # Find the sections; only non-empty ones that hold entries need their own call.
    # Skills and summary are covered by the whole-resume call.
    sections = split_sections(text)
    readable = [s for s in sections if s[1] in {"experience", "education", "other"} and s[2]]

    if len(sections) < 2 or not readable:
        # shortcut: unusual layouts use the structured call; add layout-aware splitting if common.
        profile, structured, _ = structured_upload.extract(text, model)
        return profile, structured, f"structured pipeline ({model}): sections not found"
    # One thread per section, plus the resume check and the whole-resume call.
    pool = ThreadPoolExecutor(max_workers=len(readable) + 2)
    try:
        # Start the check that the document is a resume at all.
        checked = submit(pool, upload.validate_resume_document, text)
        # In parallel, read the whole-resume fields (name, filters, retrieval, summary, caveats).
        judged = submit(pool, judge, model, text)
        # In parallel, read each section's entries (evidence, education, certifications, languages).
        parts = [submit(pool, read_section, model, heading, body) for heading, _, body in readable]
        # Wait for the resume check first, so a non-resume fails before its extraction is used.
        checked.result()  # Raises for a document that isn't a resume.
        # Collect the section results in resume order.
        parts = [part.result() for part in parts]
        # Collect the whole-resume judgment.
        judgment = judged.result()


    except upload.ResumeVerificationError:
        raise
    except ValueError as exc:
        # A plain ValueError is a "not a resume" message for the user: pass it on.
        # A schema ValidationError is a ValueError too, but quotes resume content.
        if not isinstance(exc, ValidationError):
            raise
        upload.log_failure("Fast resume intake", exc)
        raise upload.ResumeVerificationError(
            "We could not verify and extract this resume/CV. Please try again."
        ) from None
    except Exception as exc:
        # Any other provider failure: log the cause, show the user a general retry message.
        upload.log_failure("Fast resume intake", exc)
        raise upload.ResumeVerificationError(
            "We could not verify and extract this resume/CV. Please try again."
        ) from None
    finally:
        # Don't wait for calls still running after a failure; their results are unused.
        pool.shutdown(wait=False, cancel_futures=True)


    # Join the whole-resume fields and every section's entries into one StructuredResume,
    # the same shape the single structured call returns.
    result = StructuredResume(
        candidate_id=judgment.candidate_id,
        name=judgment.name,
        filters=judgment.filters,
        retrieval=judgment.retrieval,
        evaluation_context=StructuredContext(
            profile_summary=judgment.profile_summary,
            experience_caveats=judgment.experience_caveats,
            **{key: [item for part in parts for item in getattr(part, key)] for key in StructuredSection.model_fields},
        ),
    )

    described = f"fast pipeline: {len(readable)} sections with {model}"
    return structured_upload.to_profile(result, text), result.model_dump(), described
