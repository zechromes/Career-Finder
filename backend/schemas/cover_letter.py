"""A one-page cover letter written for one job from the candidate's own resume."""

from pydantic import BaseModel, Field


class CoverLetterDraft(BaseModel):
    """What the model writes."""

    name: str = ""
    contact: list[str] = Field(default_factory=list)
    # Contact person, their title, company and address, only as the posting states them.
    recipient: list[str] = Field(default_factory=list)
    # "Re: <position>, <reference> – <company>"; the reference only when the posting gives one.
    subject: str = ""
    greeting: str = ""
    # Opening (why them), 2-3 middle paragraphs (why you), closing (summary and interview request).
    paragraphs: list[str] = Field(default_factory=list)
    sign_off: str = ""


class CoverLetter(CoverLetterDraft):
    # Sentences naming a figure found in neither the resume nor the posting; check before use.
    unverified: list[str] = Field(default_factory=list)
    # Web pages the company research cited; empty when the search found nothing or failed.
    sources: list[str] = Field(default_factory=list)
    model: str = ""
    generated_at: float = 0
