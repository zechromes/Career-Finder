"""Validation models for evaluation; independent of processing logic."""

from typing import Literal, Optional
from pydantic import BaseModel, ConfigDict, Field
from pydantic.json_schema import SkipJsonSchema


FIT_SCORE_DESCRIPTION = (
    "Your final decision on overall candidate suitability, from 1 (clearly unsuitable) "
    "to 10 (excellent fit). Bands: 8-10 strong_match, 5-7 review, 1-4 not_suitable."
)


class IdentifiedRequirement(BaseModel):
    model_config = ConfigDict(extra="forbid")
    requirement: str
    importance: Literal["must_have", "nice_to_have", "unclear"]
    job_quote: str
    section: str
    type: Literal[
        "skill", "experience", "education", "eligibility", "responsibility", "other"
    ]


class ExtractedRequirements(BaseModel):
    model_config = ConfigDict(extra="forbid")
    requirements: list[IdentifiedRequirement]


class SharedRequirement(IdentifiedRequirement):
    requirement_id: str


class RequirementSet(BaseModel):
    model_config = ConfigDict(extra="forbid")
    posting_hash: str
    extraction_version: str
    extraction_model: str
    requirements: list[SharedRequirement]


class RequirementVerdict(BaseModel):
    model_config = ConfigDict(extra="forbid")
    requirement: str
    importance: Literal["must_have", "nice_to_have", "unclear"]
    requirement_id: str = ""
    section: str = ""
    type: Literal[
        "skill", "experience", "education", "eligibility", "responsibility", "other"
    ] = "other"
    verdict: Literal["met", "partial", "not_met", "unknown"]
    job_quote: str
    resume_quotes: list[str] = Field(
        default_factory=list,
        description="Every short verbatim resume passage that supports this verdict, usually one to three, from any section; empty when the resume does not mention the requirement.",
    )
    explanation: str = ""


class JobEvaluation(BaseModel):
    model_config = ConfigDict(extra="forbid")
    requirement_verdicts: list[RequirementVerdict] = Field(
        default_factory=list,
        description="Return one verdict for every shared requirement_id, preserving its canonical fields exactly. Quote resume evidence verbatim. A requirement the resume does not mention is not_met with empty resume_quotes.",
    )
    work_type: Literal["remote", "hybrid", "on-site", "unknown"] = Field(
        default="unknown",
        description="Work arrangement explicitly stated in the job. Unknown if absent.",
    )
    about_company: str = Field(
        default="",
        description="Company overview supported only by the job posting; empty if absent.",
    )
    candidate_requirements: list[str] = Field(
        default_factory=list,
        description="Copy requirement text from the shared criteria list; never independently identify additional requirements.",
    )
    salary: Optional[str] = Field(
        default=None,
        description="Salary explicitly stated in the posting, preserving currency, range, pay period and qualifiers. Never estimate; null if absent.",
    )
    experience_alignment: Literal["meets", "gap", "unknown"] = Field(
        default="unknown",
        description="Does professional experience and scope meet the job's mandatory requirements?",
    )
    minimum_professional_years: Optional[float] = Field(
        default=None,
        ge=0,
        description="Explicit mandatory minimum professional years; null if absent or only preferred.",
    )
    required_experience_evidence: str = Field(
        default="",
        description="Verbatim job text supporting the mandatory experience/seniority requirement, or empty if unknown.",
    )
    fit_score: Optional[int] = Field(
        default=None,
        ge=1,
        le=10,
        description=FIT_SCORE_DESCRIPTION,
    )
    fit_category: Literal["strong_match", "review", "not_suitable"] = Field(
        default="review",
        description="Derived by the application from fit_score: 8-10 strong_match, 5-7 review, 1-4 not_suitable.",
    )
    rule_exception: str = Field(
        default="",
        description="If the verdict sets aside one of the career-level or seniority rules, name the rule and explain why, quoting the posting. Empty otherwise.",
    )
    mismatch_reason: str = Field(
        default="",
        description="Short reason for review or not_suitable, especially an experience or seniority mismatch.",
    )
    is_strong_fit: bool = Field(
        default=False,
        description="Is the candidate a strong fit for this role based purely on their technical stack and experience?",
    )
    match_rationale: str = Field(
        description="A 2-sentence evidence-based explanation of whether the candidate meets the role's experience and core requirements, including any gaps."
    )
    missing_skills: list[str] = Field(
        description="Specific technical skills required by the job that are missing from the resume."
    )
    apply_url: str = Field(
        description="The exact URL to apply for the job from the provided metadata."
    )



class VerdictOutput(BaseModel):
    """One verdict as the model returns it; align_assessment adds the shared fields."""

    model_config = ConfigDict(extra="forbid")
    requirement_id: str
    verdict: Literal["met", "partial", "not_met", "unknown"]
    resume_quotes: list[str] = Field(
        default_factory=list,
        description="1-3 short verbatim resume passages supporting the verdict; empty when the resume does not mention the requirement.",
    )


class AssessmentOutput(JobEvaluation):
    """The model-facing schema: verdicts carry no echoed requirement text, and
    candidate_requirements is filled from the shared list, so neither is asked for."""

    requirement_verdicts: list[VerdictOutput] = Field(
        default_factory=list,
        description="Exactly one verdict per shared requirement_id: only requirement_id, verdict and resume_quotes.",
    )
    candidate_requirements: SkipJsonSchema[list[str]] = Field(default_factory=list)
    # The model returns only the score; the application derives the verdict from it.
    fit_score: int = Field(ge=1, le=10, description=FIT_SCORE_DESCRIPTION)
    fit_category: SkipJsonSchema[Literal["strong_match", "review", "not_suitable"]] = "review"

class ReferencedRequirement(BaseModel):
    """Extraction-only source coordinates; persisted criteria keep exact quotes."""

    model_config = ConfigDict(extra="forbid")
    requirement: str
    importance: Literal["must_have", "nice_to_have", "unclear"]
    type: Literal[
        "skill", "experience", "education", "eligibility", "responsibility", "other"
    ]
    source_start: int = Field(strict=True, ge=1)
    source_end: int = Field(strict=True, ge=1)
    section: str


class ReferencedRequirements(BaseModel):
    model_config = ConfigDict(extra="forbid")
    requirements: list[ReferencedRequirement]
