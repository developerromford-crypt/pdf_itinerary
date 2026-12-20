import base64
import hashlib
import os
import time
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional
from urllib.parse import urlparse

os.environ.setdefault("LITELLM_LOCAL_MODEL_COST_MAP", "True")
import litellm

# Newer models (e.g. gemini-3.8-flash) reject some OpenAI-style settings such as `temperature`.
# Drop unsupported settings instead of failing the whole request.
litellm.drop_params = True

from cryptography.fernet import Fernet, InvalidToken
from sqlalchemy.orm import Session

from backend.ai.providers import (
    AI_PROVIDERS,
    DEFAULT_PROVIDER,
    FALLBACK_ORDER,
    friendly_reason,
    is_account_error,
    is_fallback_eligible_error,
    mask_api_key,
)
from backend.config import RUNNING_ON_VERCEL, settings

AI_REQUEST_TIMEOUT_SECONDS = 150
# Total time all attempts (models and providers) may use for one request. Vercel ends a request at
# 300 s, so stop early enough to still save and return the "AI not reachable" answer.
AI_TOTAL_BUDGET_SECONDS = 240
from backend.models import AIProviderConfig, AIUsageLog


def _get_cipher() -> Fernet:
    """Derive a Fernet key from APP_ENCRYPTION_KEY or a deterministic app secret."""
    raw = settings.APP_ENCRYPTION_KEY.strip()
    if raw:
        try:
            return Fernet(raw.encode("utf-8"))
        except Exception:
            pass
    digest = hashlib.sha256(f"romford-holidays-{settings.APP_NAME}".encode("utf-8")).digest()
    return Fernet(base64.urlsafe_b64encode(digest))


def encrypt_secret(plaintext: str) -> str:
    if not plaintext:
        return ""
    return _get_cipher().encrypt(plaintext.encode("utf-8")).decode("utf-8")


def decrypt_secret(ciphertext: str | None) -> str:
    if not ciphertext:
        return ""
    try:
        return _get_cipher().decrypt(ciphertext.encode("utf-8")).decode("utf-8")
    except (InvalidToken, Exception):
        return ""


def _env_api_key(provider_name: str) -> str:
    mapping = {
        "openai": settings.OPENAI_API_KEY,
        "anthropic": settings.ANTHROPIC_API_KEY,
        "gemini": settings.GEMINI_API_KEY,
        "omniroute": settings.OMNIROUTE_API_KEY,
    }
    return mapping.get(provider_name, "")


def _env_default_model(provider_name: str) -> str:
    mapping = {
        "openai": settings.OPENAI_DEFAULT_MODEL,
        "anthropic": settings.ANTHROPIC_DEFAULT_MODEL,
        "gemini": settings.GEMINI_DEFAULT_MODEL,
        "omniroute": settings.OMNIROUTE_DEFAULT_MODEL,
    }
    return mapping.get(provider_name, AI_PROVIDERS[provider_name]["default_model"])


def seed_ai_providers(db: Session) -> None:
    """Ensure all supported AI providers exist in the database without overwriting user changes."""
    existing = {p.provider_name: p for p in db.query(AIProviderConfig).all()}
    default_name = settings.DEFAULT_AI_PROVIDER.lower() if settings.DEFAULT_AI_PROVIDER else DEFAULT_PROVIDER
    fallback_list = settings.fallback_order_list or FALLBACK_ORDER

    for idx, (name, meta) in enumerate(AI_PROVIDERS.items()):
        if name in existing:
            continue
        env_key = _env_api_key(name)
        priority = fallback_list.index(name) + 1 if name in fallback_list else 10 + idx
        cfg = AIProviderConfig(
            provider_name=name,
            display_name=meta["display_name"],
            is_enabled=True,
            is_default=(name == default_name),
            fallback_priority=0 if name == default_name else priority,
            default_model=_env_default_model(name),
            available_models=(settings.omniroute_models_list if name == "omniroute" and settings.OMNIROUTE_MODELS.strip()
                              else meta["available_models"]),
            api_base_url=settings.OMNIROUTE_BASE_URL if name == "omniroute" else meta["api_base_url"],
            encrypted_api_key=encrypt_secret(env_key) if env_key else None,
        )
        db.add(cfg)
    db.commit()


def get_provider_status_list(db: Session) -> List[Dict[str, Any]]:
    """Return safe provider configurations (never exposing plaintext API keys)."""
    seed_ai_providers(db)
    rows = db.query(AIProviderConfig).order_by(AIProviderConfig.is_default.desc(), AIProviderConfig.fallback_priority.asc()).all()
    result = []
    for row in rows:
        raw_key = decrypt_secret(row.encrypted_api_key) or _env_api_key(row.provider_name)
        result.append(
            {
                "id": row.id,
                "provider_name": row.provider_name,
                "display_name": row.display_name,
                "is_enabled": row.is_enabled,
                "is_default": row.is_default,
                "fallback_priority": row.fallback_priority,
                "default_model": row.default_model,
                "available_models": row.available_models or [],
                "api_base_url": row.api_base_url,
                "has_api_key": bool(raw_key),
                "masked_api_key": mask_api_key(raw_key),
                "last_health_status": row.last_health_status,
                "last_checked_at": row.last_checked_at.isoformat() if row.last_checked_at else None,
            }
        )
    return result


class AIUnavailableError(RuntimeError):
    """No provider could answer. `friendly` lists a plain-English reason per provider for staff."""

    def __init__(self, message: str, reasons: Dict[str, str]):
        super().__init__(message)
        self.reasons = reasons

    @property
    def friendly(self) -> str:
        return "\n".join(f"- **{name}:** {reason}" for name, reason in self.reasons.items())


def _is_local_address(url: Optional[str]) -> bool:
    """True for gateways on this computer or the office network (localhost, 127.x, 10.x, 192.168.x)."""
    host = (urlparse(url).hostname or "").lower() if url else ""
    return host in ("localhost", "0.0.0.0", "::1") or host.endswith(".localhost") or host.startswith(("127.", "10.", "192.168."))


def _resolve_litellm_model(provider_name: str, model: str) -> str:
    if provider_name == "omniroute":
        # OmniRoute exposes an OpenAI-compatible /v1 endpoint; LiteLLM routes via openai/<model> with api_base
        return model if model.startswith("openai/") else f"openai/{model}"
    if provider_name == "anthropic" and not model.startswith("anthropic/"):
        return f"anthropic/{model}"
    if provider_name == "gemini" and not model.startswith("gemini/"):
        return f"gemini/{model}"
    return model


class AIGateway:
    """Central Multi-AI Gateway with model routing, fallback, and usage/error logging."""

    def __init__(self, db: Session):
        self.db = db
        seed_ai_providers(db)

    def _ordered_candidates(self, preferred_provider: Optional[str] = None) -> List[AIProviderConfig]:
        enabled = (
            self.db.query(AIProviderConfig)
            .filter(AIProviderConfig.is_enabled.is_(True))
            .order_by(AIProviderConfig.is_default.desc(), AIProviderConfig.fallback_priority.asc())
            .all()
        )
        if preferred_provider:
            pref = [p for p in enabled if p.provider_name == preferred_provider.lower()]
            rest = [p for p in enabled if p.provider_name != preferred_provider.lower()]
            return pref + rest
        return enabled

    def _log_usage(
        self,
        provider_name: str,
        model: str,
        operation: str,
        success: bool,
        latency_ms: float,
        prompt_tokens: int = 0,
        completion_tokens: int = 0,
        total_tokens: int = 0,
        error_type: Optional[str] = None,
        error_message: Optional[str] = None,
        fallback_used: bool = False,
    ) -> None:
        log = AIUsageLog(
            provider_name=provider_name,
            model=model,
            operation=operation,
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
            total_tokens=total_tokens,
            latency_ms=round(latency_ms, 2),
            success=success,
            error_type=error_type,
            error_message=error_message,
            fallback_used=fallback_used,
        )
        self.db.add(log)
        self.db.commit()

    def _release_db_connection(self) -> None:
        """
        Give the database connection back to the pool before a slow AI call (it can take minutes).
        Neon closes connections that sit idle inside an open transaction, which made the next
        write fail with "server closed the connection unexpectedly". Only done when the session
        has no unsaved changes, so a caller's pending work is never committed by surprise.
        """
        if self.db.new or self.db.dirty or self.db.deleted:
            return
        if self.db.in_transaction():
            self.db.commit()

    def complete(
        self,
        messages: List[Dict[str, str]],
        operation: str = "chat",
        preferred_provider: Optional[str] = None,
        preferred_model: Optional[str] = None,
        temperature: float = 0.4,
        max_tokens: int = 3500,
        response_format: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        """Execute a chat completion through the Model Router with controlled fallback."""
        candidates = self._ordered_candidates(preferred_provider)
        if not candidates:
            raise RuntimeError("No AI providers are enabled in configuration.")

        errors: List[str] = []
        reasons: Dict[str, str] = {}  # display name -> plain-English reason it did not answer
        started = time.perf_counter()
        for idx, cfg in enumerate(candidates):
            api_key = decrypt_secret(cfg.encrypted_api_key) or _env_api_key(cfg.provider_name)
            if not api_key:
                errors.append(f"{cfg.provider_name}: API key not configured")
                continue  # not listed for staff: an unused provider is not a problem
            if RUNNING_ON_VERCEL and _is_local_address(cfg.api_base_url):
                # e.g. OmniRoute on the office PC: a cloud server cannot reach it, so do not wait for it.
                errors.append(f"{cfg.provider_name}: runs on a local computer ({cfg.api_base_url}), not reachable from the hosted app")
                reasons[cfg.display_name] = friendly_reason("not reachable from the hosted app")
                continue

            first_model = preferred_model if (idx == 0 and preferred_model) else cfg.default_model
            # If a model is overloaded or rate-limited, try this provider's other listed models first.
            backups = [m for m in (cfg.available_models or []) if isinstance(m, str) and m != first_model]
            models_to_try = [first_model] + backups[:2]

            for model_idx, model_to_use in enumerate(models_to_try):
                remaining = AI_TOTAL_BUDGET_SECONDS - (time.perf_counter() - started)
                if remaining < 15:
                    errors.append(f"time budget of {AI_TOTAL_BUDGET_SECONDS}s used up")
                    reasons.setdefault(cfg.display_name, friendly_reason("time budget"))
                    raise AIUnavailableError("AI providers did not answer in time: " + " | ".join(errors), reasons)
                litellm_model = _resolve_litellm_model(cfg.provider_name, model_to_use)
                kwargs: Dict[str, Any] = {
                    "model": litellm_model,
                    "messages": messages,
                    "api_key": api_key,
                    "temperature": temperature,
                    "max_tokens": max_tokens,
                    # A stuck or overloaded model hands over to the next model/provider instead of hanging
                    "timeout": min(AI_REQUEST_TIMEOUT_SECONDS, remaining),
                    # No hidden retries inside LiteLLM: this gateway does its own model/provider fallback
                    "num_retries": 0,
                    "max_retries": 0,
                }
                if cfg.api_base_url:
                    kwargs["api_base"] = cfg.api_base_url
                if response_format:
                    kwargs["response_format"] = response_format

                self._release_db_connection()
                start = time.perf_counter()
                try:
                    resp = litellm.completion(**kwargs)
                    elapsed_ms = (time.perf_counter() - start) * 1000
                    usage = getattr(resp, "usage", None)
                    p_tok = getattr(usage, "prompt_tokens", 0) or 0
                    c_tok = getattr(usage, "completion_tokens", 0) or 0
                    t_tok = getattr(usage, "total_tokens", p_tok + c_tok) or (p_tok + c_tok)
                    content = resp.choices[0].message.content or ""
                    used_fallback = idx > 0 or model_idx > 0

                    self._log_usage(
                        provider_name=cfg.provider_name,
                        model=model_to_use,
                        operation=operation,
                        success=True,
                        latency_ms=elapsed_ms,
                        prompt_tokens=p_tok,
                        completion_tokens=c_tok,
                        total_tokens=t_tok,
                        fallback_used=used_fallback,
                    )
                    return {
                        "content": content,
                        "provider": cfg.provider_name,
                        "model": model_to_use,
                        "fallback_used": used_fallback,
                        "usage": {
                            "prompt_tokens": p_tok,
                            "completion_tokens": c_tok,
                            "total_tokens": t_tok,
                        },
                    }
                except Exception as exc:
                    elapsed_ms = (time.perf_counter() - start) * 1000
                    err_type = type(exc).__name__
                    self._log_usage(
                        provider_name=cfg.provider_name,
                        model=model_to_use,
                        operation=operation,
                        success=False,
                        latency_ms=elapsed_ms,
                        error_type=err_type,
                        error_message=str(exc)[:1000],
                        fallback_used=(idx > 0 or model_idx > 0),
                    )
                    errors.append(f"{cfg.provider_name}/{model_to_use} ({err_type}): {exc}")
                    reasons[cfg.display_name] = friendly_reason(f"{err_type} {exc}")

                    # Only fall back for rate limits, temporary outages, or availability problems
                    if not is_fallback_eligible_error(exc):
                        raise RuntimeError(
                            f"AI request failed on {cfg.provider_name} with non-retryable error: {exc}"
                        ) from exc
                    if is_account_error(exc):
                        break  # no credits or a rejected key affect every model: go to the next provider
                    # eligible error: try the next model of this provider, then the next provider

        if not reasons:
            reasons["AI providers"] = "no API key saved. Add one in AI Settings"
        raise AIUnavailableError("All configured AI providers failed or lacked API keys: " + " | ".join(errors), reasons)

    def test_provider_connection(self, provider_name: str) -> Dict[str, Any]:
        """Run a lightweight health check against a single provider without fallback."""
        cfg = (
            self.db.query(AIProviderConfig)
            .filter(AIProviderConfig.provider_name == provider_name.lower())
            .first()
        )
        if not cfg:
            raise ValueError(f"Unknown provider: {provider_name}")

        api_key = decrypt_secret(cfg.encrypted_api_key) or _env_api_key(cfg.provider_name)
        if not api_key:
            cfg.last_health_status = "missing_key"
            cfg.last_checked_at = datetime.now(timezone.utc)
            self.db.commit()
            return {
                "provider_name": cfg.provider_name,
                "ok": False,
                "status": "missing_key",
                "message": "No API key configured for this provider.",
            }

        litellm_model = _resolve_litellm_model(cfg.provider_name, cfg.default_model)
        kwargs: Dict[str, Any] = {
            "model": litellm_model,
            "messages": [{"role": "user", "content": "Reply with OK"}],
            "api_key": api_key,
            "max_tokens": 5,
            "temperature": 0,
        }
        if cfg.api_base_url:
            kwargs["api_base"] = cfg.api_base_url

        start = time.perf_counter()
        try:
            litellm.completion(**kwargs)
            elapsed_ms = (time.perf_counter() - start) * 1000
            cfg.last_health_status = "healthy"
            cfg.last_checked_at = datetime.now(timezone.utc)
            self.db.commit()
            self._log_usage(
                provider_name=cfg.provider_name,
                model=cfg.default_model,
                operation="health_check",
                success=True,
                latency_ms=elapsed_ms,
            )
            return {
                "provider_name": cfg.provider_name,
                "ok": True,
                "status": "healthy",
                "latency_ms": round(elapsed_ms, 2),
                "message": f"Connected to {cfg.display_name} ({cfg.default_model}) successfully.",
            }
        except Exception as exc:
            elapsed_ms = (time.perf_counter() - start) * 1000
            cfg.last_health_status = "error"
            cfg.last_checked_at = datetime.now(timezone.utc)
            self.db.commit()
            self._log_usage(
                provider_name=cfg.provider_name,
                model=cfg.default_model,
                operation="health_check",
                success=False,
                latency_ms=elapsed_ms,
                error_type=type(exc).__name__,
                error_message=str(exc)[:1000],
            )
            return {
                "provider_name": cfg.provider_name,
                "ok": False,
                "status": "error",
                "message": f"{cfg.display_name}: {friendly_reason(f'{type(exc).__name__} {exc}')}. (Details: {str(exc)[:200]})",
            }
