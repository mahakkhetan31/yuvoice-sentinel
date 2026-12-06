"""Data retention and compliance lifecycle management for SENTINEL.

Separates short-lived operational conversation payloads (`conversation_events`,
`session_states`, identifiable `calls` customer hashes) from immutable
compliance audit logs (`audit_logs` and referenced `evaluation_decisions`).
"""

from __future__ import annotations

import hashlib
import uuid
from datetime import datetime, timedelta, timezone
from typing import List, Optional

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from src.core.config import Settings
from src.core.logging import get_logger
from src.core.schemas import RetentionRunOut
from src.database.models import (
    AuditLog,
    CallRecord,
    ConversationEvent,
    RetentionRunLog,
    SessionState,
)

logger = get_logger("sentinel.retention")

ANONYMIZED_HASH_PREFIX = "ANONYMIZED_"


class RetentionService:
    """Executes configurable data-retention policies while preserving immutable audit logs."""

    def __init__(self, settings: Optional[Settings] = None) -> None:
        self.default_conv_days = settings.conversation_retention_days if settings else 90
        self.default_audit_days = settings.audit_retention_days if settings else 365

    def run_lifecycle(
        self,
        db: Session,
        *,
        conversation_retention_days: Optional[int] = None,
        audit_retention_days: Optional[int] = None,
        dry_run: bool = False,
        triggered_by: str = "manual",
        reference_time: Optional[datetime] = None,
    ) -> RetentionRunOut:
        """Purge/anonymize expired conversation data without mutating audit_logs."""
        conv_days = conversation_retention_days or self.default_conv_days
        aud_days = audit_retention_days or self.default_audit_days
        now_utc = (reference_time or datetime.now(timezone.utc)).astimezone(timezone.utc)
        conv_cutoff = now_utc - timedelta(days=conv_days)
        aud_cutoff = now_utc - timedelta(days=aud_days)

        expired_events_count = int(
            db.execute(
                select(func.count(ConversationEvent.id)).where(ConversationEvent.timestamp < conv_cutoff)
            ).scalar_one()
        )
        expired_sessions_count = int(
            db.execute(
                select(func.count(SessionState.call_id)).where(SessionState.updated_at < conv_cutoff)
            ).scalar_one()
        )
        expired_calls = (
            db.execute(
                select(CallRecord).where(
                    CallRecord.updated_at < conv_cutoff,
                    ~CallRecord.customer_id_hash.startswith(ANONYMIZED_HASH_PREFIX),
                )
            )
            .scalars()
            .all()
        )
        calls_to_anonymize = len(expired_calls)

        total_audit_count = int(db.execute(select(func.count(AuditLog.audit_id))).scalar_one())
        archive_eligible_audit = int(
            db.execute(
                select(func.count(AuditLog.audit_id)).where(AuditLog.timestamp < aud_cutoff)
            ).scalar_one()
        )

        if not dry_run:
            if expired_events_count > 0:
                db.execute(
                    delete(ConversationEvent).where(ConversationEvent.timestamp < conv_cutoff)
                )
            if expired_sessions_count > 0:
                db.execute(
                    delete(SessionState).where(SessionState.updated_at < conv_cutoff)
                )
            for call_row in expired_calls:
                anon_digest = hashlib.sha256(call_row.call_id.encode("utf-8")).hexdigest()[:16]
                call_row.customer_id_hash = f"{ANONYMIZED_HASH_PREFIX}{anon_digest}"
                if call_row.status == "ACTIVE":
                    call_row.status = "PURGED"

        run_id = f"ret_{uuid.uuid4().hex[:16]}"
        run_row = RetentionRunLog(
            run_id=run_id,
            executed_at=now_utc,
            conversation_retention_days=conv_days,
            audit_retention_days=aud_days,
            conversation_cutoff=conv_cutoff,
            audit_cutoff=aud_cutoff,
            events_purged=expired_events_count,
            sessions_purged=expired_sessions_count,
            calls_anonymized=calls_to_anonymize,
            audit_records_preserved=total_audit_count,
            audit_records_eligible_for_archive=archive_eligible_audit,
            dry_run=dry_run,
            triggered_by=triggered_by,
        )
        db.add(run_row)
        db.commit()

        logger.info(
            "Retention lifecycle execution completed",
            extra={
                "extra_fields": {
                    "run_id": run_id,
                    "dry_run": dry_run,
                    "conversation_retention_days": conv_days,
                    "audit_retention_days": aud_days,
                    "events_purged": expired_events_count,
                    "sessions_purged": expired_sessions_count,
                    "calls_anonymized": calls_to_anonymize,
                    "audit_records_preserved": total_audit_count,
                    "audit_records_eligible_for_archive": archive_eligible_audit,
                }
            },
        )

        return RetentionRunOut(
            run_id=run_id,
            executed_at=now_utc,
            conversation_retention_days=conv_days,
            audit_retention_days=aud_days,
            conversation_cutoff=conv_cutoff,
            audit_cutoff=aud_cutoff,
            events_purged=expired_events_count,
            sessions_purged=expired_sessions_count,
            calls_anonymized=calls_to_anonymize,
            audit_records_preserved=total_audit_count,
            audit_records_eligible_for_archive=archive_eligible_audit,
            dry_run=dry_run,
            triggered_by=triggered_by,
        )

    def list_runs(self, db: Session, *, limit: int = 50) -> List[RetentionRunOut]:
        rows = (
            db.execute(
                select(RetentionRunLog).order_by(RetentionRunLog.executed_at.desc()).limit(limit)
            )
            .scalars()
            .all()
        )
        return [
            RetentionRunOut(
                run_id=r.run_id,
                executed_at=r.executed_at,
                conversation_retention_days=r.conversation_retention_days,
                audit_retention_days=r.audit_retention_days,
                conversation_cutoff=r.conversation_cutoff,
                audit_cutoff=r.audit_cutoff,
                events_purged=r.events_purged,
                sessions_purged=r.sessions_purged,
                calls_anonymized=r.calls_anonymized,
                audit_records_preserved=r.audit_records_preserved,
                audit_records_eligible_for_archive=r.audit_records_eligible_for_archive,
                dry_run=r.dry_run,
                triggered_by=r.triggered_by,
            )
            for r in rows
        ]
