"""Protected administrative data-retention lifecycle routes."""

from __future__ import annotations

from typing import List

from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy.orm import Session

from src.api.deps import get_db_session, require_protected_access
from src.audit.retention import RetentionService
from src.core.schemas import RetentionRunOut, RetentionRunRequest

router = APIRouter(tags=["admin-retention"], dependencies=[Depends(require_protected_access)])


def get_retention_service(request: Request) -> RetentionService:
    return request.app.state.retention_service


@router.post("/admin/retention/run", response_model=RetentionRunOut)
def run_retention_lifecycle(
    payload: RetentionRunRequest,
    db: Session = Depends(get_db_session),
    svc: RetentionService = Depends(get_retention_service),
) -> RetentionRunOut:
    return svc.run_lifecycle(
        db,
        conversation_retention_days=payload.conversation_retention_days,
        audit_retention_days=payload.audit_retention_days,
        dry_run=payload.dry_run,
        triggered_by=payload.triggered_by,
    )


@router.get("/admin/retention/runs", response_model=List[RetentionRunOut])
def list_retention_runs(
    limit: int = Query(default=50, ge=1, le=200),
    db: Session = Depends(get_db_session),
    svc: RetentionService = Depends(get_retention_service),
) -> List[RetentionRunOut]:
    return svc.list_runs(db, limit=limit)
