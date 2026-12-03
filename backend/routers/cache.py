"""HTTP routes for the local caches shown on the Settings page."""

from typing import Literal
from fastapi import APIRouter
from backend.schemas.contracts import CacheStatus

CacheName = Literal[
    "job_collections",
    "job_descriptions",
    "linkedin_descriptions",
    "job_embeddings",
    "job_index",
    "job_requirements",
    "hyde_queries",
]


def build_router(handlers):
    router = APIRouter()

    ####################################
    # - Endpoint: GET /api/settings/cache
    ####################################
    # - Description: List each local cache with its file count and size on disk.
    # - Output: HTTP 200. JSON array of CacheStatus.
    @router.get("/api/settings/cache", response_model=list[CacheStatus])
    def get_caches():
        return handlers.status()

    #######################################
    # - Endpoint: DELETE /api/settings/cache
    #######################################
    # - Description: Clear every cache; each rebuilds on the next search.
    # - Output: HTTP 200 with the updated statuses; 409 while a search or upload runs.
    @router.delete("/api/settings/cache", response_model=list[CacheStatus])
    def clear_all_caches():
        return handlers.clear(list(handlers.CACHES))

    ##############################################
    # - Endpoint: DELETE /api/settings/cache/{name}
    ##############################################
    # - Description: Clear one cache.
    # - Output: HTTP 200 with the updated statuses; 409 while a search or upload runs.
    @router.delete("/api/settings/cache/{name}", response_model=list[CacheStatus])
    def clear_cache(name: CacheName):
        return handlers.clear([name])

    return router
