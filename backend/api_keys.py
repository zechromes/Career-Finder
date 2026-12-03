"""Provider and job-board API keys saved from the Settings page; saved keys override .env."""

import json
import os
import threading
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request as URLRequest, urlopen
from dotenv import load_dotenv
from fastapi import HTTPException
from backend.paths import API_KEYS_FILE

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
_LOCK = threading.Lock()
# Values from .env or the shell, restored when a saved key is removed.
_ENV_FALLBACK = {}


def _read():
    try:
        return json.loads(API_KEYS_FILE.read_text())
    except (OSError, ValueError):
        return {}


def _write(saved):
    API_KEYS_FILE.parent.mkdir(parents=True, exist_ok=True)
    # Owner-only: the file holds credentials.
    fd = os.open(API_KEYS_FILE, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as handle:
        json.dump(saved, handle)


def _values(saved, provider):
    # Single keys are stored as a string (older files too); Adzuna as [app ID, key].
    value = saved.get(provider)
    return [value] if isinstance(value, str) else value


def _apply(provider, values):
    for variable, value in zip(PROVIDERS[provider][1], values):
        os.environ[variable] = value


def load():
    """Apply saved keys over .env at startup so every SDK client and board picks them up."""
    load_dotenv()
    with _LOCK:
        for _, variables, _ in PROVIDERS.values():
            for variable in variables:
                _ENV_FALLBACK[variable] = os.environ.get(variable)
        saved = _read()
        for provider in saved:
            if provider in PROVIDERS:
                _apply(provider, _values(saved, provider))


def _provider(provider):
    if provider not in PROVIDERS:
        raise HTTPException(404, "Unknown provider.")
    return PROVIDERS[provider]


def _forget_checks():
    from backend.evaluation.providers import forget_availability

    forget_availability(["claude", "gpt", "gemini"])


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


def status():
    saved = _read()
    result = []
    for provider, (label, variables, _) in PROVIDERS.items():
        env = [_ENV_FALLBACK.get(variable) or "" for variable in variables]
        values = _values(saved, provider) or env
        key = values[-1] if all(values) else ""
        result.append(
            {
                "provider": provider,
                "label": label,
                "source": "settings" if provider in saved else "env" if key else None,
                "needs_app_id": len(variables) == 2,
                # Never return the key itself.
                "hint": f"…{key[-4:]}" if len(key) >= 12 else "",
            }
        )
    return result


def save(provider, key, app_id=""):
    key, app_id = key.strip(), app_id.strip()
    if not key:
        raise HTTPException(422, "Enter an API key.")
    two = len(_provider(provider)[1]) == 2
    if two and not app_id:
        raise HTTPException(422, "Enter the app ID too.")
    values = [app_id, key] if two else [key]
    validate(provider, *values)
    with _LOCK:
        saved = _read()
        saved[provider] = values if two else key
        _write(saved)
        _apply(provider, values)
    _forget_checks()
    return status()


def remove(provider):
    variables = _provider(provider)[1]
    with _LOCK:
        saved = _read()
        saved.pop(provider, None)
        _write(saved)
        for variable in variables:
            if _ENV_FALLBACK.get(variable):
                os.environ[variable] = _ENV_FALLBACK[variable]
            else:
                os.environ.pop(variable, None)
    _forget_checks()
    return status()
