"""Playground responses: one pipeline stage run on its own, never saved."""

from typing import Any, Literal

from pydantic import BaseModel, Field

from backend.schemas.resume import ResumeProfile


class UnsupportedEntry(BaseModel):
    field: str
    entry: str
    found_share: float


class UploadCheck(BaseModel):
    source_text_available: bool
    missing_fields: list[str]
    empty_sections: list[str]
    entries_checked: int
    unsupported_entries: list[UnsupportedEntry]
    skills_not_in_resume: list[str]
    years_check: str


class PhaseTiming(BaseModel):
    name: str
    calls: int
    seconds: float


class Latency(BaseModel):
    """Wall time of the whole stage and of each named step inside it. Steps can nest
    or run concurrently, so they don't add up to the total."""

    total_seconds: float
    phases: list[PhaseTiming]


class UploadPlayground(BaseModel):
    profile: ResumeProfile
    check: UploadCheck
    latency: Latency
    # The model that read the resume.
    model: str
    # The structured pipeline's raw output (docs/prompts/Resume_extraction_structure.md); null otherwise.
    structured: dict | None = None


class BenchmarkLabels(BaseModel):
    """Hand labels for one resume; anything left empty is not scored."""

    years_of_experience: float | None = Field(default=None, ge=0)
    career_level: Literal["graduate", "entry", "junior", "mid", "senior", "unknown"] | None = None
    work_entries: int | None = Field(default=None, ge=0)
    education_entries: int | None = Field(default=None, ge=0)
    tech_skills: list[str] = Field(default_factory=list, max_length=200)


class BenchmarkRun(BaseModel):
    config: str
    repeat: int
    ok: bool
    # What ran, or "failed: <error type>".
    note: str
    latency: Latency
    # Numbers only: counts, errors, and 1.0/0.0 for yes/no checks; null = not measured.
    metrics: dict[str, float | None]


class BenchmarkConfig(BaseModel):
    config: str
    runs: int
    success_rate: float
    # Fast runs that fell back to the single call because sections weren't found.
    fell_back: int
    median_seconds: float | None
    p90_seconds: float | None
    max_seconds: float | None
    # Mean of each run metric over successful runs.
    metrics: dict[str, float | None]


class UploadBenchmark(BaseModel):
    labelled: bool
    configs: list[BenchmarkConfig]
    runs: list[BenchmarkRun]


class PlaygroundJob(BaseModel):
    title: str
    company: str
    location: str
    board: str
    posted_at: str
    url: str
    description_chars: int
    # Sent back to the retrieval stage; the playground keeps no server-side copy.
    description: str = ""


class DropCount(BaseModel):
    stage: str
    reason: str
    board: str
    count: int


class DroppedJob(BaseModel):
    title: str
    company: str
    location: str
    board: str
    posted_at: str = ""
    stage: str
    reason: str
    url: str


class VectorRecord(BaseModel):
    # What a real search embeds and stores in ChromaDB for one kept job.
    text: str
    # Tokens in text for the embedding model (cl100k_base, text-embedding-3-small).
    tokens: int
    metadata: dict[str, str | int | float | bool | None]


class IngestionProgress(BaseModel):
    # The playground ingestion in flight, read while its POST is still running.
    running: bool
    status: str
    # Eligible postings kept so far.
    jobs: int


class IngestionPlayground(BaseModel):
    status: str
    messages: list[str]
    collected: dict[str, int]
    counts: list[DropCount]
    jobs: list[PlaygroundJob]
    # Aligned with jobs; kept out of PlaygroundJob so later stages never send it back.
    records: list[VectorRecord]
    dropped: list[DroppedJob]
    latency: Latency


class PreFilterRequest(BaseModel):
    # Without a profile, years_exp and target_seniority are unknown; the filter is unchanged.
    profile: ResumeProfile | None = None
    locations: list[str] = Field(default_factory=list, max_length=20)
    work_type: Literal["any", "remote", "hybrid", "on-site"] = "any"
    posted_days_old: Literal[0, 1, 7, 30] = 7
    # Ingestion's vector_record metadata per kept job, in job order.
    records: list[dict[str, str | int | float | bool | None]] = Field(min_length=1, max_length=1000)


class Place(BaseModel):
    city: str
    country: str


class UserMetadata(BaseModel):
    """The user's side, normalized with the rules ingestion applies to jobs."""

    places: list[Place]
    # "unknown" = any arrangement.
    work_arrangement: str
    posted_after_ts: int | None
    # Never hard-filtered; passed forward for post-retrieval's soft seniority and fit rules.
    years_exp: int | None
    target_seniority: str


class PreFilterResult(BaseModel):
    index: int
    kept: bool
    # Every clause the job fails.
    reasons: list[str]


class PreFilterPlayground(BaseModel):
    user: UserMetadata
    # The Chroma `where` Retrieval applies; None = every job is eligible.
    where: dict[str, Any] | None
    results: list[PreFilterResult]


class RetrievalQuery(BaseModel):
    text: str = Field(min_length=1, max_length=20000)
    weight: float = Field(gt=0, le=1000, allow_inf_nan=False)


class QueryRequest(BaseModel):
    profile: ResumeProfile
    # Target roles; the query architect treats them as preferred_domains.
    queries: list[str] = Field(min_length=1, max_length=20)


class QueryPlayground(BaseModel):
    queries: list[RetrievalQuery]
    latency: Latency


class RetrievalRequest(QueryRequest):
    jobs: list[PlaygroundJob] = Field(min_length=1, max_length=1000)
    # Queries from the queries stage, searched as given; when absent they are built here.
    search_queries: list[RetrievalQuery] | None = Field(default=None, min_length=1, max_length=50)
    # Pre-Retrieval's Chroma `where`: dense and BM25 search only the jobs it keeps.
    where: dict[str, Any] | None = None


class RankedJob(BaseModel):
    rank: int
    title: str
    company: str
    location: str
    board: str
    url: str
    # Fused RRF score from Retrieval; 0 for a job no query ranked.
    score: float = Field(ge=0, allow_inf_nan=False)


class RetrievalPlayground(BaseModel):
    queries: list[RetrievalQuery]
    ranked: list[RankedJob]
    total_jobs: int
    latency: Latency


class PostRetrievalRequest(BaseModel):
    profile: ResumeProfile
    # The jobs Retrieval ranked (their indexed metadata is rebuilt from these) and its list.
    jobs: list[PlaygroundJob] = Field(min_length=1, max_length=1000)
    ranked: list[RankedJob] = Field(min_length=1, max_length=1000)
    # From Pre-Retrieval; never re-derived here.
    career_level: Literal["graduate", "entry", "junior", "mid", "senior", "unknown"] = "unknown"
    relevant_years_experience: int | None = Field(default=None, ge=0, le=80)
    rerank: bool = True
    # 0 = all.
    rerank_pool_size: Literal[50, 100, 150, 0] = 100
    seniority_penalty: bool = True
    # Both apply the overall years multiplier. skill_score adds a per-skill years adjustment;
    # skill_penalty also takes the lowest per-skill years step (stricter of the two wins).
    years_rule: Literal["skill_score", "skill_penalty"] = "skill_score"
    top_k: Literal[15, 50, 100, 0] = 15


class SkillMatch(BaseModel):
    skill: str
    required: int
    # dated: years from dated entries; undated: evidence without dates; listed: skills section only.
    kind: Literal["dated", "undated", "listed", "none"]
    years: float | None = None


class PostRankedJob(RankedJob):
    """rank is the final rank; score is still the Retrieval RRF score."""

    retrieval_rank: int
    final_rank: int
    # Positive = moved up from its Retrieval rank.
    rank_delta: int
    seniority_level: str
    min_years_exp: int
    rerank_score: float
    # seniority_multiplier = min(level, years) when the penalty is on; years follows years_rule.
    level_multiplier: float = 1.0
    years_multiplier: float = 1.0
    seniority_multiplier: float
    # Posting sentences that state a number of years, so a phrase the rules missed is visible.
    years_sentences: list[str] = []
    skill_matches: list[SkillMatch] = []
    skill_adjustment: float = 0.0
    final_score: float


class PostRetrievalPlayground(BaseModel):
    ranked: list[PostRankedJob]
    # False when the cross-encoder was off or failed: rerank_score is min-max RRF then.
    reranked: bool
    pool_size: int
    total_jobs: int
    # Jobs left after step 1's deduplication.
    unique_jobs: int = 0
    # Jobs whose posting stated years for at least one skill.
    skill_years_jobs: int = 0
    latency: Latency


EvaluationProvider = Literal["gemini", "claude", "gpt", "ollama"]


class GenerationRequest(BaseModel):
    profile: ResumeProfile
    # The jobs Retrieval ranked and Post-Retrieval's shortlist of them.
    jobs: list[PlaygroundJob] = Field(min_length=1, max_length=1000)
    shortlist: list[RankedJob] = Field(min_length=1, max_length=100)
    providers: list[EvaluationProvider] = Field(min_length=1, max_length=4)


class ModelAssessment(BaseModel):
    """One model's verdict on one job; error is set instead when the model failed."""

    fit_category: Literal["strong_match", "review", "not_suitable"] | None = None
    rationale: str = ""
    mismatch_reason: str = ""
    experience_alignment: str = ""
    missing_skills: list[str] = Field(default_factory=list)
    error: str = ""


class GenerationJob(BaseModel):
    rank: int
    title: str
    company: str
    location: str
    url: str
    # Keyed by provider.
    assessments: dict[str, ModelAssessment]


class GenerationModel(BaseModel):
    provider: EvaluationProvider
    model_id: str
    seconds: float
    evaluated: int
    failed: int


class GenerationPlayground(BaseModel):
    models: list[GenerationModel]
    jobs: list[GenerationJob]
    latency: Latency
