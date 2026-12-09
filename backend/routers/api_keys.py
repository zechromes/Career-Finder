"""HTTP routes for provider and job-board API keys; the browser stores the keys."""

from typing import Literal
from fastapi import APIRouter
from backend.schemas.contracts import ApiKeyInput, ApiKeyStatus

Provider = Literal["openai", "anthropic", "google", "serpapi", "adzuna"]


def build_router(handlers):
    router = APIRouter()

    ###################################
    # - Endpoint: GET /api/settings/keys
    ###################################
    # - Description: Show which providers the server's .env covers. Keys kept in the browser
    #   are not known to the server.
    # - Output: HTTP 200. JSON array of ApiKeyStatus; keys are never returned, only the last 4 chars.
    @router.get("/api/settings/keys", response_model=list[ApiKeyStatus])
    def get_api_keys():
        return handlers.status()

    #######################################################
    # - Endpoint: POST /api/settings/keys/{provider}/verify
    #######################################################
    # - Description: Check the key (with app_id for Adzuna) with the provider before the
    #   browser stores it. The server does not save it.
    # - Output: HTTP 204 when valid; 422 when the provider rejects the key; 502 when the
    #   provider cannot be reached.
    @router.post(
        "/api/settings/keys/{provider}/verify",
        status_code=204,
        operation_id="verify_api_key",
    )
    def verify_api_key(provider: Provider, body: ApiKeyInput):
        handlers.verify(provider, body.api_key, body.app_id)

    return router
