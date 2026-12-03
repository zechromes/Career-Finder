"""Local caches listed and cleared from the Settings page; every one rebuilds on demand."""

import os
import shutil
from pathlib import Path
from fastapi import HTTPException
from backend import paths, runs

# Name -> (label, environment override, default directory).
CACHES = {
    "job_collections": (
        "Collected searches (reused for 15 min)",
        "JOB_COLLECTION_CACHE_DIR",
        paths.JOB_COLLECTION_CACHE_DIR,
    ),
    "job_descriptions": (
        "Job descriptions",
        "JOBSPY_DESCRIPTION_CACHE_DIR",
        paths.JOB_DESCRIPTION_CACHE_DIR,
    ),
    "linkedin_descriptions": (
        "LinkedIn descriptions",
        "LINKEDIN_DESCRIPTION_CACHE_DIR",
        paths.LINKEDIN_DESCRIPTION_CACHE_DIR,
    ),
    "job_embeddings": (
        "Job embeddings",
        "JOB_EMBEDDING_CACHE_DIR",
        paths.JOB_EMBEDDING_CACHE_DIR,
    ),
    "job_index": ("Shared job search index", "JOB_INDEX_DIR", paths.JOB_INDEX_DIR),
    "job_requirements": (
        "Extracted job requirements",
        None,
        paths.JOB_REQUIREMENT_CACHE_DIR,
    ),
    "hyde_queries": ("Generated search ads (HyDE)", None, paths.HYDE_QUERY_CACHE_DIR),
}


def _directory(name):
    _, variable, default = CACHES[name]
    return Path((variable and os.getenv(variable)) or default)


def status():
    result = []
    for name, (label, _, _) in CACHES.items():
        files = [
            item for item in _directory(name).rglob("*") if item.is_file()
        ]
        result.append(
            {
                "name": name,
                "label": label,
                "files": len(files),
                "bytes": sum(item.stat().st_size for item in files),
            }
        )
    return result


def _clear(name):
    if name != "job_index":
        shutil.rmtree(_directory(name), ignore_errors=True)
        return
    from chromadb.api.shared_system_client import SharedSystemClient
    from backend.search.matching import shared_index

    with shared_index._LOCK:
        shutil.rmtree(_directory(name), ignore_errors=True)
        shared_index._CORPORA.clear()
        # Chroma keeps one client per path; a stale one would point at deleted files.
        SharedSystemClient.clear_system_cache()


def clear(names):
    # shortcut: not every worker registers under RUNS_LOCK, so a search starting at the
    # same instant can still race; add a shared start gate if that ever bites.
    with runs.RUNS_LOCK:
        if runs.ACTIVE_WORKERS:
            raise HTTPException(
                409, "A search or upload is running. Clear the cache after it finishes."
            )
        for name in names:
            _clear(name)
    return status()
