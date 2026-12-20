from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from backend.ai.gateway import (
    AIGateway,
    encrypt_secret,
    get_provider_status_list,
    seed_ai_providers,
)
from backend.database import get_db
from backend.models import AIProviderConfig, AIUsageLog
from backend.schemas import AIProviderUpdateRequest

router = APIRouter(prefix="/api/ai", tags=["AI Settings"])


@router.get("/providers")
def list_providers(db: Session = Depends(get_db)):
    return {"providers": get_provider_status_list(db)}


@router.put("/providers/{provider_name}")
def update_provider(
    provider_name: str,
    payload: AIProviderUpdateRequest,
    db: Session = Depends(get_db),
):
    seed_ai_providers(db)
    cfg = (
        db.query(AIProviderConfig)
        .filter(AIProviderConfig.provider_name == provider_name.lower())
        .first()
    )
    if not cfg:
        raise HTTPException(status_code=404, detail=f"Provider '{provider_name}' not found")

    if payload.is_enabled is not None:
        cfg.is_enabled = payload.is_enabled
    if payload.is_default is True:
        # Ensure only one default provider at a time
        db.query(AIProviderConfig).update({AIProviderConfig.is_default: False})
        cfg.is_default = True
        cfg.is_enabled = True
    if payload.fallback_priority is not None:
        cfg.fallback_priority = payload.fallback_priority
    if payload.default_model:
        cfg.default_model = payload.default_model.strip()
    if payload.available_models is not None:
        cfg.available_models = payload.available_models
    if payload.api_base_url is not None:
        cfg.api_base_url = payload.api_base_url.strip() or None
    if payload.api_key is not None and payload.api_key.strip():
        cfg.encrypted_api_key = encrypt_secret(payload.api_key.strip())

    db.commit()
    return {"providers": get_provider_status_list(db)}


@router.post("/providers/{provider_name}/test")
def test_provider(provider_name: str, db: Session = Depends(get_db)):
    gateway = AIGateway(db)
    try:
        return gateway.test_provider_connection(provider_name)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@router.get("/usage")
def get_usage_logs(limit: int = 50, db: Session = Depends(get_db)):
    logs = db.query(AIUsageLog).order_by(AIUsageLog.created_at.desc()).limit(limit).all()
    return {
        "logs": [
            {
                "id": l.id,
                "provider_name": l.provider_name,
                "model": l.model,
                "operation": l.operation,
                "prompt_tokens": l.prompt_tokens,
                "completion_tokens": l.completion_tokens,
                "total_tokens": l.total_tokens,
                "latency_ms": l.latency_ms,
                "success": l.success,
                "error_type": l.error_type,
                "error_message": l.error_message,
                "fallback_used": l.fallback_used,
                "created_at": l.created_at.isoformat() if l.created_at else None,
            }
            for l in logs
        ]
    }
