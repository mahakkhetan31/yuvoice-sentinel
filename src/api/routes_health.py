"""Health and readiness endpoints."""

from __future__ import annotations

from fastapi import APIRouter, Request, status
from fastapi.responses import JSONResponse
from sqlalchemy import text

from src.core.schemas import HealthResponse, ReadinessResponse

router = APIRouter(tags=["health"])


@router.get("/health", response_model=HealthResponse)
def health_check(request: Request) -> HealthResponse:
    settings = request.app.state.settings
    return HealthResponse(status="ok", app_version=settings.app_version)


@router.get("/ready", response_model=ReadinessResponse)
def readiness_check(request: Request) -> JSONResponse:
    settings = request.app.state.settings
    engine = request.app.state.engine
    pm = request.app.state.policy_manager
    nlp = request.app.state.nlp_service

    errors: dict[str, str] = {}
    db_ok = False
    dialect = "unknown"
    try:
        dialect = engine.dialect.name
        with engine.connect() as conn:
            conn.execute(text("SELECT 1"))
        db_ok = True
    except Exception as exc:
        errors["database"] = f"Database connectivity check failed: {exc}"

    active_policies = pm.list_policies(enabled_only=True)
    policies_ok = len(active_policies) > 0 and getattr(request.app.state, "policy_load_error", None) is None
    if not policies_ok:
        errors["policies"] = getattr(request.app.state, "policy_load_error", None) or "No active policies loaded."

    model_ok = nlp.is_loaded
    if not model_ok:
        errors["nlp_model"] = nlp.load_error or "NLP safety model is not loaded."

    ready = db_ok and policies_ok and model_ok
    payload = ReadinessResponse(
        status="ready" if ready else "degraded",
        app_version=settings.app_version,
        database_connected=db_ok,
        database_dialect=dialect,
        policies_loaded=policies_ok,
        active_policies_count=len(active_policies),
        policy_bundle_version=pm.bundle_version,
        nlp_model_loaded=model_ok,
        model_version=nlp.model_version,
        cold_warmup_ms=getattr(request.app.state, "cold_warmup_ms", None),
        warmup_inference_ms=getattr(request.app.state, "warmup_inference_ms", None),
        errors=errors,
    )
    code = status.HTTP_200_OK if ready else status.HTTP_503_SERVICE_UNAVAILABLE
    return JSONResponse(status_code=code, content=payload.model_dump(mode="json"))
