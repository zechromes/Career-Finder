"""Model hub: every model ID and every LLM/embedding client is built here.

Callers ask for a client (`profile_llm`, `evaluation_llm`, `resume_check_llm`,
`requirement_extraction_llm`, `embeddings`) instead of constructing one. Each default
model can be overridden by the environment variable named beside it (.env or Settings);
keys come from the browser's request, else .env. Provider SDKs are imported inside each function so
tests can patch them (e.g. `langchain_openai.ChatOpenAI`).
"""

import os
import re

from backend import api_keys
from backend.evaluation.telemetry import streaming_options

# --- Model IDs -----------------------------------------------------------------------

# Job evaluation, one per provider. Override: {PROVIDER}_EVALUATION_MODEL.
EVALUATION_DEFAULTS = {
    "gemini": "gemini-4-hydrogen",
    "claude": "claude-sonnet-5-5",
    "gpt": "gpt-6.1-terra",
}
# Playground only: a local model through Ollama's OpenAI-compatible API. Searches keep
# EVALUATION_DEFAULTS, so Settings and the search form never offer it.
PLAYGROUND_DEFAULTS = {**EVALUATION_DEFAULTS, "ollama": "qwen3:8b"}

# Profile-side reading (CLI extraction, HyDE ads, query planning). Override: {PROVIDER}_PROFILE_MODEL.
PROFILE_MODELS = {"openai": "gpt-6.1-terra"}

# Resume upload extraction. Override: OPENAI_UPLOAD_MODEL (old name; any claude-*,
# ollama/<name> or OpenAI ID works).
UPLOAD_MODEL = "claude-haiku-5-5"

# Check that an uploaded file is a resume at all. Override: OPENAI_RESUME_CHECK_MODEL.
RESUME_CHECK_MODEL = "gpt-4o-mini"

# Per-posting requirement extraction. Override: REQUIREMENT_EXTRACTION_MODEL.
REQUIREMENT_EXTRACTION_MODEL = "gpt-4o-mini"

# Posting and profile embeddings. No override: changing it invalidates the shared
# index and the embedding cache, which are keyed by this name.
EMBEDDING_MODEL = "text-embedding-3-small"

OLLAMA_BASE_URL_DEFAULT = "http://localhost:11434/v1"


def evaluation_model_id(provider):
    if provider not in PLAYGROUND_DEFAULTS:
        raise ValueError("Evaluation provider must be gemini, claude or gpt.")
    return (
        os.getenv(f"{provider.upper()}_EVALUATION_MODEL")
        or PLAYGROUND_DEFAULTS[provider]
    )


def profile_model_id(provider):
    return os.getenv(f"{provider.upper()}_PROFILE_MODEL") or PROFILE_MODELS[provider]


def upload_model_id() -> str:
    return os.getenv("OPENAI_UPLOAD_MODEL") or UPLOAD_MODEL


def resume_check_model_id() -> str:
    return os.getenv("OPENAI_RESUME_CHECK_MODEL") or RESUME_CHECK_MODEL


def requirement_extraction_model_id() -> str:
    return os.getenv("REQUIREMENT_EXTRACTION_MODEL") or REQUIREMENT_EXTRACTION_MODEL


# --- Clients -------------------------------------------------------------------------


def _key(variable):
    """This browser's key (or .env's) for the client; empty lets the SDK report it missing."""
    value = api_keys.get(variable)
    return {"api_key": value} if value else {}


def _ollama_base_url():
    return os.getenv("OLLAMA_BASE_URL") or OLLAMA_BASE_URL_DEFAULT


def profile_llm(model):
    """One client for resume reading. The model ID picks the provider: claude-* uses
    Anthropic, ollama/<name> a local Ollama model, anything else OpenAI."""
    # Reasoning is off where the model allows it, else at its lowest level: it made
    # extraction slow (most of Haiku 5.5's time) without being asked for.
    if model.startswith("claude-"):
        from langchain_anthropic import ChatAnthropic

        low = {"reasoning_effort": "low"}
        if model.startswith(("claude-opus-5-5", "claude-fable", "claude-mythos")):
            reasoning = low  # Can't disable.
        elif model.startswith("claude-sonnet-5-5"):
            reasoning = {"thinking": {"type": "between_tools"}, **low}  # Its "off"; rejects disabled.
        elif model.startswith("claude-haiku-5-5"):
            reasoning = {"thinking": {"type": "disabled"}, **low}
        else:  # Older models (Haiku 4.5, Sonnet 4.5) reject effort.
            reasoning = {"thinking": {"type": "disabled"}}
        # The SDK's default output limit is too small for a full profile.
        return ChatAnthropic(
            model=model,
            **_key("ANTHROPIC_API_KEY"),
            default_request_timeout=180.0,
            max_retries=1,
            max_tokens=16000,
            **reasoning,
        )
    from langchain_openai import ChatOpenAI

    if model.startswith("ollama/"):
        # Ollama's OpenAI-compatible API, as in the evaluation playground.
        return ChatOpenAI(
            model=model.removeprefix("ollama/"),
            base_url=_ollama_base_url(),
            api_key="ollama",  # Ollama ignores the key, but the client requires one.
            timeout=600.0,  # Local generation of a full profile is slow on a laptop.
            max_retries=0,
        )

    if model.startswith(("gpt-3", "gpt-4")):
        sampling = {"temperature": 0}
    elif re.match(r"gpt-5\.", model):
        sampling = {"reasoning_effort": "none"}
    elif re.match(r"gpt-5(-|$)", model):
        sampling = {"reasoning_effort": "minimal"}  # The first GPT-5 models predate "none".
    else:
        sampling = {"reasoning_effort": "low"}  # gpt-6.1-sol and o-series: low is the floor.
    return ChatOpenAI(
        model=model, **_key("OPENAI_API_KEY"), timeout=180.0, max_retries=1, **sampling
    )


def evaluation_reasoning_options(provider):
    """Low reasoning on every known evaluation model; other overrides keep provider defaults."""
    model = evaluation_model_id(provider)
    if provider == "gpt" and model in {"gpt-6.1-sol", "gpt-6.1-terra"}:
        return {"reasoning_effort": "low"}
    if provider == "gemini" and model in {"gemini-3.6-flash", "gemini-4-argon", "gemini-4-hydrogen"}:
        return {"thinking_level": "low"}
    if provider == "claude" and model == "claude-sonnet-5-5":
        # Sent as output_config.effort; Sonnet 5.5 otherwise thinks at high effort.
        return {"reasoning_effort": "low"}
    return {}


def evaluation_llm(provider):
    """Select the evaluation provider independently of the resume model."""
    if provider == "gemini":
        from langchain_google_genai import ChatGoogleGenerativeAI

        return ChatGoogleGenerativeAI(
            model=evaluation_model_id(provider),
            **_key("GOOGLE_API_KEY"),
            **streaming_options(provider),
            **evaluation_reasoning_options(provider),
            # Gemini uses fixed sampling defaults; omit unsupported overrides.
            # The shared policy controls retries and cooldown, avoiding a
            # separate retry burst from each concurrent SDK request.
            timeout=90.0,
            max_retries=0,
        )
    if provider == "claude":
        from langchain_anthropic import ChatAnthropic

        return ChatAnthropic(
            model=evaluation_model_id(provider),
            **_key("ANTHROPIC_API_KEY"),
            **streaming_options(provider),
            # Adaptive thinking counts toward max_tokens, and each requirement can
            # list several resume quotes; 16,000 is the safe non-streaming ceiling.
            default_request_timeout=180.0,
            max_retries=1,
            max_tokens=16000,
            **evaluation_reasoning_options(provider),
        )
    if provider == "gpt":
        from langchain_openai import ChatOpenAI

        try:
            timeout = min(
                600, max(30, int(os.getenv("GPT_EVALUATION_TIMEOUT_SECONDS", "180")))
            )
        except ValueError:
            timeout = 180
        return ChatOpenAI(
            model=evaluation_model_id(provider),
            **_key("OPENAI_API_KEY"),
            **streaming_options(provider),
            timeout=float(timeout),
            max_retries=1,
            **evaluation_reasoning_options(provider),
        )
    if provider == "ollama":
        from langchain_openai import ChatOpenAI

        return ChatOpenAI(
            model=evaluation_model_id(provider),
            base_url=_ollama_base_url(),
            # Ollama ignores the key, but the client requires one.
            api_key="ollama",
            # Local generation of the full assessment is slow on a laptop.
            timeout=600.0,
            max_retries=0,
        )
    raise ValueError("Evaluation provider must be gemini, claude or gpt.")


def resume_check_llm():
    from langchain_openai import ChatOpenAI

    return ChatOpenAI(
        model=resume_check_model_id(),
        **_key("OPENAI_API_KEY"),
        timeout=90.0,
        max_retries=1,
        temperature=0,
    )


def requirement_extraction_llm():
    from langchain_openai import ChatOpenAI

    return ChatOpenAI(
        model=requirement_extraction_model_id(),
        **_key("OPENAI_API_KEY"),
        timeout=90.0,
        max_retries=1,
    )


def embeddings():
    from langchain_openai import OpenAIEmbeddings

    return OpenAIEmbeddings(model=EMBEDDING_MODEL, **_key("OPENAI_API_KEY"))
