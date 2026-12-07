"""Structured resume intake, used by real uploads: one call fills the RAG schema in
docs/prompts/Resume_extraction_structure.md, then code maps it onto ResumeProfile so the later
stages and the upload check keep working.
"""

import math
from concurrent.futures import ThreadPoolExecutor

from pydantic import ValidationError

from backend.observability import stage, submit
from backend.paths import PROJECT_ROOT
from backend.profiles import extraction, upload
from backend.schemas.resume import EntryEvidence, ResumeProfile, ResumeSection, StructuredResume

PROMPT_FILE = PROJECT_ROOT / "docs" / "prompts" / "Resume_extraction_structure.md"
# Month names for turning "2023-04" into "April 2023".
MONTHS = "January February March April May June July August September October November December".split()
# The old profile's evidence types and career levels are narrower than the new schema's.
TYPES = {"competition": "hackathon", "volunteer": "other", "freelance": "job"}
# The profile section heading each non-job entry type is listed under.
SECTIONS = {"project": "Projects", "competition": "Competitions", "volunteer": "Volunteering", "other": "Other"}


def system_prompt():
    """The doc's rules and schema: everything before its one-shot example."""
    return PROMPT_FILE.read_text(encoding="utf-8").split("### EXAMPLE")[0].strip()


def user_prompt(text):
    """The doc's one-shot example, then the resume to read."""
    template = "### EXAMPLE" + PROMPT_FILE.read_text(encoding="utf-8").split("### EXAMPLE", 1)[1]
    return template.strip().replace("{{RAW_RESUME_TEXT}}", text)


def _date(value):
    """Turn "2023-04" into "April 2023" and "present" into "Present"; keep anything else."""
    if not value:
        return ""
    if value.lower() == "present":
        return "Present"
    year, _, month = value.partition("-")
    return f"{MONTHS[int(month) - 1]} {year}" if month.isdigit() and 1 <= int(month) <= 12 else value


def _entry(*parts):
    """One profile line from (title, organization, start, end, highlights):
    "Title | Organization | April 2023 – Present | highlights", without empty trailing parts."""
    start, end = _date(parts[2]), _date(parts[3])
    dates = " – ".join(filter(None, [start, end]))
    return " | ".join([parts[0], parts[1] or "", dates, "\n".join(parts[4])]).rstrip(" |")


def to_profile(result: StructuredResume, text: str) -> ResumeProfile:
    """Map the new structured schema onto the older ResumeProfile the rest of the app uses."""
    f, r, c = result.filters, result.retrieval, result.evaluation_context
    work, others, evidence = [], {}, []
    # Paid work goes to work history; projects, competitions etc. to their own sections.
    # Every entry is also kept as evidence with its dates and skills for job matching.
    for e in c.evidence:
        line = _entry(e.title, e.organization, e.start, e.end, e.highlights)
        if e.type in {"job", "internship", "freelance"}:
            work.append(line)
        else:
            others.setdefault(SECTIONS[e.type], []).append(line)
        evidence.append(EntryEvidence(
            entry=line, type=TYPES.get(e.type, e.type), start=e.start or "", end=e.end or "",
            summary=e.highlights[0] if e.highlights else "",
            hard_skills=e.hard_skills, soft_skills=e.soft_skills,
        ))
    education = [
        _entry(", ".join(filter(None, [d.degree, d.field_of_study])), d.institution, d.start, d.end, [])
        for d in c.education
    ]
    # Certifications and languages become extra sections, one line each.
    if c.certifications:
        others["Certifications"] = [" | ".join(filter(None, [x.name, x.issuer, x.year])) for x in c.certifications]
    if c.languages:
        others["Languages"] = [" | ".join(filter(None, [x.language, x.proficiency])) for x in c.languages]
    # Skills are de-duplicated keeping order; total years are rounded half up;
    # "executive" becomes "senior", the highest level the old profile knows.
    return ResumeProfile(
        name=result.name or "",
        work_history=work,
        education=education,
        sections=[ResumeSection(heading=h, entries=e) for h, e in others.items()],
        tech_skills=list(dict.fromkeys(r.primary_hard_skills + r.secondary_hard_skills)),
        soft_skills=r.soft_skills,
        entry_evidence=evidence,
        years_of_experience=f.relevant_domain_years,
        total_years_experience=math.floor(f.total_work_years + 0.5),
        career_level="senior" if f.career_level == "executive" else f.career_level,
        experience_evidence=c.experience_caveats,
        preferred_domains=r.target_titles,
        profile=c.profile_summary,
        source_text=text,
    )


@stage("resume.structured")
def extract(text, model=None):
    """(profile, structured JSON, model used). The document check runs alongside the call."""
    model = model or upload.upload_model_id()
    # Run the resume check and the extraction at the same time to save waiting.
    pool = ThreadPoolExecutor(max_workers=2)
    try:
        checked = submit(pool, upload.validate_resume_document, text)
        read = submit(
            pool, extraction.structured_output, model, StructuredResume, system_prompt(), user_prompt(text)
        )
        checked.result()  # Raises for a document that isn't a resume.
        result = read.result()
    except (ValueError, upload.ResumeVerificationError) as exc:
        # User-facing messages ("not a resume", "couldn't verify") pass through unchanged.
        # A schema ValidationError is a ValueError too, but quotes resume content.
        if not isinstance(exc, ValidationError):
            raise
        upload.log_failure("Structured resume intake", exc)
        raise upload.ResumeVerificationError(
            "We could not verify and extract this resume/CV. Please try again."
        ) from None
    except Exception as exc:
        # Any other provider failure: log the cause, show the user a general retry message.
        upload.log_failure("Structured resume intake", exc)
        raise upload.ResumeVerificationError(
            "We could not verify and extract this resume/CV. Please try again."
        ) from None
    finally:
        # Don't wait for a call still running after a failure; its result is unused.
        pool.shutdown(wait=False, cancel_futures=True)
    return to_profile(result, text), result.model_dump(), model
