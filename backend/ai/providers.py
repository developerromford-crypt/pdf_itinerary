from typing import Dict, List

DEFAULT_PROVIDER = "openai"
FALLBACK_ORDER = ["anthropic", "gemini", "omniroute"]

AI_PROVIDERS: Dict[str, dict] = {
    "openai": {
        "display_name": "OpenAI",
        "default_model": "gpt-4.1-mini",
        "available_models": [
            "gpt-4.1-mini",
            "gpt-4o-mini",
            "gpt-4.1",
            "gpt-4o",
        ],
        "api_base_url": None,
        "litellm_prefix": "",
    },
    "anthropic": {
        "display_name": "Anthropic Claude",
        # Current Claude models (the Claude 3.x models were retired)
        "default_model": "claude-sonnet-5-5",
        "available_models": [
            "claude-sonnet-5-5",
            "claude-haiku-5-5",
            "claude-opus-5-5",
        ],
        "api_base_url": None,
        "litellm_prefix": "anthropic/",
    },
    "gemini": {
        "display_name": "Google Gemini",
        "default_model": "gemini/gemini-3.5-flash",
        "available_models": [
            "gemini/gemini-3.5-flash",
            "gemini/gemini-flash-latest",
            "gemini/gemini-3.8-flash",
        ],
        "api_base_url": None,
        "litellm_prefix": "",
    },
    "omniroute": {
        "display_name": "OmniRoute Gateway",
        "default_model": "openai/gpt-4o-mini",
        "available_models": [
            "openai/gpt-4o-mini",
            "openai/gpt-4o",
            "anthropic/claude-3-5-sonnet-latest",
            "gemini/gemini-3.8-flash",
        ],
        "api_base_url": "http://localhost:20128/v1",
        "litellm_prefix": "openai/",
    },
}

# Errors that qualify for automatic fallback (rate limits, outages, availability)
RETRYABLE_ERROR_KEYWORDS: List[str] = [
    "rate limit",
    "ratelimit",
    "429",
    "too many requests",
    "service unavailable",
    "503",
    "502",
    "504",
    "500",
    "bad gateway",
    "gateway timeout",
    "timeout",
    "timed out",
    "connection error",
    "apiconnectionerror",
    "overloaded",
    "temporarily unavailable",
    # Provider set-up problems (wrong/missing key, model not available on this provider):
    # the request itself is fine, so another model or provider can answer it.
    "authentication",
    "unauthorized",
    "401",
    "403",
    "permission denied",
    "invalid api key",
    "invalid_api_key",
    "api key not valid",
    "no active credentials",
    "notfounderror",
    "404",
    "model not found",
    "model_not_found",
    "does not exist",
]


def is_fallback_eligible_error(exc: Exception) -> bool:
    """True for rate-limit, outage or availability errors and provider set-up problems (not bad requests)."""
    msg = str(exc).lower()
    exc_name = type(exc).__name__.lower()
    combined = f"{exc_name} {msg}"
    # Account problems (no credits, bad key) arrive as 400 Bad Request from some providers (e.g. Anthropic's
    # "credit balance is too low"); another provider can still answer, so they are never a reason to stop.
    return any(kw in combined for kw in RETRYABLE_ERROR_KEYWORDS) or is_account_error(exc)


# Problems with the whole account or key, not with one model: trying this provider's other models is pointless.
ACCOUNT_ERROR_KEYWORDS: List[str] = [
    "no credits", "insufficient_quota", "exceeded your current quota", "billing", "credit balance",
    "invalid api key", "invalid_api_key", "incorrect api key", "api key not valid", "authentication",
    "unauthorized", "401", "permission denied", "no active credentials", "account is not active",
]

# Plain-English reason per error, for staff (first match wins).
_FRIENDLY_REASONS = [
    (("no credits", "insufficient_quota", "exceeded your current quota", "credit balance", "billing"),
     "the account has no credits left. Add credits on the provider's billing page"),
    (("invalid api key", "invalid_api_key", "incorrect api key", "api key not valid", "authentication", "unauthorized", "401"),
     "the API key was rejected. Check it in AI Settings"),
    (("no active credentials",), "the gateway has no working account connected"),
    (("not reachable from the hosted app",), "runs on the office computer, so the website cannot reach it"),
    (("api key not configured",), "no API key saved"),
    (("high demand", "overloaded", "503", "service unavailable", "temporarily unavailable"),
     "busy right now (high demand). Try again in a few minutes"),
    (("timeout", "timed out", "time budget"), "did not answer in time"),
    (("429", "rate limit", "ratelimit", "too many requests"), "rate limit reached. Wait a minute and try again"),
    (("notfounderror", "404", "model not found", "model_not_found", "does not exist"),
     "the selected model is not available. Pick another model in AI Settings"),
    (("connection error", "apiconnectionerror"), "could not be reached"),
]


def is_account_error(exc: Exception) -> bool:
    text = f"{type(exc).__name__} {exc}".lower()
    return any(kw in text for kw in ACCOUNT_ERROR_KEYWORDS)


def friendly_reason(text: str) -> str:
    low = (text or "").lower()
    for words, reason in _FRIENDLY_REASONS:
        if any(w in low for w in words):
            return reason
    return "failed: " + (text or "unknown error").strip()[:140]


def mask_api_key(key: str | None) -> str:
    """Return a safe masked representation of an API key for UI display."""
    if not key:
        return ""
    if len(key) <= 8:
        return "****"
    return f"{key[:4]}...{key[-4:]}"
