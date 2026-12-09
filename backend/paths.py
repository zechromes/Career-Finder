"""Repository paths shared by the API and pipeline; independent of working directory."""

from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
FRONTEND_DIR = PROJECT_ROOT / "frontend"
# Everything the app saves lives here (git-ignored locally; the volume in Docker).
STORAGE_DIR = PROJECT_ROOT / "storage"
RUNS_DIR = STORAGE_DIR / "runs"
DIST_DIR = FRONTEND_DIR / "dist"
JOB_EMBEDDING_CACHE_DIR = STORAGE_DIR / "cache" / "job_embeddings"

JOB_COLLECTION_CACHE_DIR = STORAGE_DIR / "cache" / "job_collections"
JOB_INDEX_DIR = STORAGE_DIR / "cache" / "job_index"
LINKEDIN_DESCRIPTION_CACHE_DIR = STORAGE_DIR / "cache" / "linkedin_descriptions"

JOB_DESCRIPTION_CACHE_DIR = STORAGE_DIR / "cache" / "job_descriptions"

JOB_REQUIREMENT_CACHE_DIR = STORAGE_DIR / "cache" / "job_requirements"
# Labeled datasets: the earlier review datasets and the ones built from job actions.
REVIEW_DATASETS_DIR = STORAGE_DIR / "data" / "evaluation_datasets"
# Generated HyDE job ads; derived from resumes, so private like the other caches.
HYDE_QUERY_CACHE_DIR = STORAGE_DIR / "cache" / "hyde_queries"

