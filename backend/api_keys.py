"""Provider and job-board API keys that each browser brings and keeps itself.

The browser sends its keys with every request (one X-Key-* header per variable). The
server uses them for that request and the work it starts, never stores or logs them,
and falls back to .env (for local installs) when a browser sends none.
"""

import hashlib
import os
from contextvars import ContextVar
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request as URLRequest, urlopen
from fastapi import HTTPException

# Provider -> (label, environment variables read by the SDKs/boards, key-check request).
# Values are given in variable order; only Adzuna needs two (app ID, then key).
PROVIDERS = {
    "openai": (
        "OpenAI GPT",
        ("OPENAI_API_KEY",),
        lambda key: URLRequest(
            "https://api.openai.com/v1/models",
            headers={"Authorization": f"Bearer {key}"},
        ),
    ),
    "anthropic": (
        "Anthropic Claude",
        ("ANTHROPIC_API_KEY",),
        lambda key: URLRequest(
            "https://api.anthropic.com/v1/models?limit=1",
            headers={"x-api-key": key, "anthropic-version": "2023-06-01"},
        ),
    ),
    "google": (
        "Google Gemini",
        ("GOOGLE_API_KEY",),
        lambda key: URLRequest(
            "https://generativelanguage.googleapis.com/v1beta/models?pageSize=1",
            headers={"x-goog-api-key": key},
        ),
    ),
    # Account info is free: it does not use a search credit.
    "serpapi": (
        "SerpApi (Google Jobs board)",
        ("SERPAPI_API_KEY",),
        lambda key: URLRequest(
            "https://serpapi.com/account.json?" + urlencode({"api_key": key})
        ),
    ),
    # Category listing is the cheapest authenticated call (one request of the free quota).
    "adzuna": (
        "Adzuna (job board)",
        ("ADZUNA_APP_ID", "ADZUNA_APP_KEY"),
        lambda app_id, key: URLRequest(
            "https://api.adzuna.com/v1/api/jobs/gb/categories?"
            + urlencode({"app_id": app_id, "app_key": key})
        ),
    ),
}
VARIABLES = [variable for _, variables, _ in PROVIDERS.values() for variable in variables]
# Keys sent with the current request. Worker threads receive a copy of this context, so a
# search keeps its browser's keys in memory until it finishes.
_KEYS = ContextVar("provider_keys", default={})


# Header that carries a variable, e.g. X-Key-OPENAI-API-KEY.
def header(variable):
    # Hyphens, not underscores: common proxies (nginx) drop headers with underscores.
    return "x-key-" + variable.lower().replace("_", "-")


# The key to use now: this browser's, else the server's .env value, else None.
def get(variable):
    return _KEYS.get().get(variable) or os.environ.get(variable) or None


# Short one-way tag of the key in use, so per-key caches never mix two users' keys.
def fingerprint(variable):
    key = get(variable) or ""
    return hashlib.sha256(key.encode()).hexdigest()[:16] if key else ""


# Runs before every request: make the browser's keys available to the code it calls.
async def middleware(request, call_next):
    keys = {}
    for variable in VARIABLES:
        value = request.headers.get(header(variable), "").strip()
        # Same limit as the Settings form; anything longer isn't a real key.
        if value and len(value) <= 500:
            keys[variable] = value
    reset = _KEYS.set(keys)
    try:
        return await call_next(request)
    finally:
        _KEYS.reset(reset)


def _provider(provider):
    if provider not in PROVIDERS:
        raise HTTPException(404, "Unknown provider.")
    return PROVIDERS[provider]


def validate(provider, *values):
    """Make a free (or cheapest) authenticated call; fails only on rejected credentials."""
    try:
        with urlopen(_provider(provider)[2](*values), timeout=10):
            return
    except HTTPError as exc:
        if exc.code in {400, 401, 403}:
            raise HTTPException(422, "The provider rejected this API key.") from None
        raise HTTPException(
            502, f"Could not verify the key (provider returned {exc.code}). Try again."
        ) from None
    except (URLError, TimeoutError):
        raise HTTPException(502, "Could not reach the provider to verify the key.") from None


# Which providers the server's .env covers. Keys a browser holds are shown by the browser.
def status():
    result = []
    for provider, (label, variables, _) in PROVIDERS.items():
        values = [os.environ.get(variable) or "" for variable in variables]
        key = values[-1] if all(values) else ""
        result.append(
            {
                "provider": provider,
                "label": label,
                "source": "env" if key else None,
                "needs_app_id": len(variables) == 2,
                "variables": list(variables),
                # Never return the key itself.
                "hint": f"…{key[-4:]}" if len(key) >= 12 else "",
            }
        )
    return result


# Check a key with its provider before the browser stores it. Nothing is saved here.
def verify(provider, key, app_id=""):
    key, app_id = key.strip(), app_id.strip()
    if not key:
        raise HTTPException(422, "Enter an API key.")
    two = len(_provider(provider)[1]) == 2
    if two and not app_id:
        raise HTTPException(422, "Enter the app ID too.")
    validate(provider, *([app_id, key] if two else [key]))
