"""FastAPI dependency injection and access-control guards."""

from __future__ import annotations

import hmac
from typing import Iterator, Optional

from fastapi import Depends, Header, HTTPException, Request, status
from sqlalchemy.orm import Session

from src.adversarial.lab import AdversarialLabService
from src.audit.repository import AuditRepository
from src.compliance.mutation_tester import PolicyMutationSimulator
from src.compliance.policy_manager import PolicyManager
from src.core.config import Settings
from src.detection.nlp_service import NLPInferenceService
from src.intervention.pipeline import SentinelPipeline


def get_app_settings(request: Request) -> Settings:
    return request.app.state.settings


def require_protected_access(
    request: Request,
    x_api_key: Optional[str] = Header(default=None, alias="X-API-Key"),
) -> None:
    """Enforce API-key access control on sensitive audit/policy/call/admin endpoints."""
    settings: Settings = request.app.state.settings
    is_prod = settings.environment.strip().lower() == "production"
    if not settings.api_key:
        if is_prod:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Production configuration requires SENTINEL_API_KEY.",
            )
        return
    if not x_api_key or not hmac.compare_digest(x_api_key, settings.api_key):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Missing or invalid X-API-Key for protected compliance resource.",
        )


def require_runtime_access(
    request: Request,
    x_api_key: Optional[str] = Header(default=None, alias="X-API-Key"),
) -> None:
    """Enforce API-key access on runtime gateway/ingestion in production or when explicitly enabled."""
    settings: Settings = request.app.state.settings
    is_prod = settings.environment.strip().lower() == "production"
    if is_prod or settings.require_gateway_auth_when_key_set:
        require_protected_access(request, x_api_key)


def get_db_session(request: Request) -> Iterator[Session]:
    factory = request.app.state.session_factory
    db = factory()
    try:
        yield db
    finally:
        db.close()


def get_pipeline(request: Request) -> SentinelPipeline:
    return request.app.state.pipeline


def get_policy_manager(request: Request) -> PolicyManager:
    return request.app.state.policy_manager


def get_nlp_service(request: Request) -> NLPInferenceService:
    return request.app.state.nlp_service


def get_audit_repo(request: Request) -> AuditRepository:
    return request.app.state.audit_repo


def get_mutation_simulator(request: Request) -> PolicyMutationSimulator:
    return request.app.state.mutation_simulator


def get_adversarial_lab(request: Request) -> AdversarialLabService:
    return request.app.state.adversarial_lab
