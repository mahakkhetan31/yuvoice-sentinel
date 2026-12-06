"""Calls, audit logs, and analytics endpoints."""

from __future__ import annotations

from datetime import datetime
from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from src.api.deps import get_audit_repo, get_db_session, require_protected_access
from src.audit.repository import AuditRepository
from src.core.schemas import (
    AnalyticsSummaryOut,
    AuditLogOut,
    CallDetailOut,
    CallSummaryOut,
    DecisionAction,
)

router = APIRouter(tags=["calls-audit-analytics"], dependencies=[Depends(require_protected_access)])


@router.get("/calls", response_model=List[CallSummaryOut])
def list_calls(
    call_status: Optional[str] = Query(default=None, alias="status"),
    limit: int = Query(default=50, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db_session),
    repo: AuditRepository = Depends(get_audit_repo),
) -> List[CallSummaryOut]:
    return repo.list_calls(db, status=call_status, limit=limit, offset=offset)


@router.get("/calls/{call_id}", response_model=CallDetailOut)
def get_call_detail(
    call_id: str,
    db: Session = Depends(get_db_session),
    repo: AuditRepository = Depends(get_audit_repo),
) -> CallDetailOut:
    detail = repo.get_call_detail(db, call_id)
    if detail is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Call '{call_id}' not found.")
    return detail


@router.get("/audit", response_model=List[AuditLogOut])
def query_audit_logs(
    call_id: Optional[str] = None,
    decision: Optional[DecisionAction] = None,
    intervention_action: Optional[DecisionAction] = None,
    policy_id: Optional[str] = None,
    start_time: Optional[datetime] = None,
    end_time: Optional[datetime] = None,
    limit: int = Query(default=100, ge=1, le=1000),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db_session),
    repo: AuditRepository = Depends(get_audit_repo),
) -> List[AuditLogOut]:
    return repo.list_audit_logs(
        db,
        call_id=call_id,
        decision=decision,
        intervention_action=intervention_action,
        policy_id=policy_id,
        start_time=start_time,
        end_time=end_time,
        limit=limit,
        offset=offset,
    )


@router.get("/analytics/summary", response_model=AnalyticsSummaryOut)
def analytics_summary(
    db: Session = Depends(get_db_session),
    repo: AuditRepository = Depends(get_audit_repo),
) -> AnalyticsSummaryOut:
    return repo.get_analytics_summary(db)
