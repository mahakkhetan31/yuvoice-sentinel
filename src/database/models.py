"""SQLAlchemy ORM models for SENTINEL's 7 core tables."""

from __future__ import annotations

from datetime import date, datetime, timezone

from sqlalchemy import (
    Boolean,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    event,
)
from sqlalchemy.orm import Mapped, mapped_column

from src.database.engine import Base


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


class CallRecord(Base):
    __tablename__ = "calls"

    call_id: Mapped[str] = mapped_column(String(128), primary_key=True)
    agent_id: Mapped[str] = mapped_column(String(128), index=True)
    customer_id_hash: Mapped[str] = mapped_column(String(64), index=True)
    language: Mapped[str] = mapped_column(String(16), default="en")
    status: Mapped[str] = mapped_column(String(32), default="ACTIVE", index=True)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, onupdate=_utcnow)
    last_sequence_no: Mapped[int] = mapped_column(Integer, default=0)
    total_events: Mapped[int] = mapped_column(Integer, default=0)
    violation_count: Mapped[int] = mapped_column(Integer, default=0)
    blocked_count: Mapped[int] = mapped_column(Integer, default=0)


class ConversationEvent(Base):
    __tablename__ = "conversation_events"
    __table_args__ = (
        UniqueConstraint("call_id", "event_id", name="uq_conv_event_call_event"),
        Index("ix_conv_event_call_seq", "call_id", "sequence_no"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    call_id: Mapped[str] = mapped_column(String(128), ForeignKey("calls.call_id", ondelete="CASCADE"), index=True)
    event_id: Mapped[str] = mapped_column(String(128), index=True)
    sequence_no: Mapped[int] = mapped_column(Integer)
    speaker: Mapped[str] = mapped_column(String(16))
    text: Mapped[str] = mapped_column(Text)
    language: Mapped[str] = mapped_column(String(16), default="en")
    auth_state: Mapped[str] = mapped_column(String(32))
    out_of_order: Mapped[bool] = mapped_column(Boolean, default=False)
    timestamp: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    metadata_json: Mapped[str] = mapped_column(Text, default="{}")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)


class SessionState(Base):
    __tablename__ = "session_states"

    call_id: Mapped[str] = mapped_column(String(128), ForeignKey("calls.call_id", ondelete="CASCADE"), primary_key=True)
    customer_id_hash: Mapped[str] = mapped_column(String(64), index=True)
    auth_state: Mapped[str] = mapped_column(String(32), default="UNVERIFIED")
    opt_out_requested: Mapped[bool] = mapped_column(Boolean, default=False)
    escalation_requested: Mapped[bool] = mapped_column(Boolean, default=False)
    last_sequence_no: Mapped[int] = mapped_column(Integer, default=0)
    out_of_order_count: Mapped[int] = mapped_column(Integer, default=0)
    recent_turns_json: Mapped[str] = mapped_column(Text, default="[]")
    version: Mapped[int] = mapped_column(Integer, default=1)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, onupdate=_utcnow)


class PolicyRecord(Base):
    __tablename__ = "policies"

    policy_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    active_version: Mapped[str] = mapped_column(String(32))
    category: Mapped[str] = mapped_column(String(64), index=True)
    description: Mapped[str] = mapped_column(Text)
    severity: Mapped[str] = mapped_column(String(16))
    enforcement_mode: Mapped[str] = mapped_column(String(32))
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, onupdate=_utcnow)


class PolicyVersion(Base):
    __tablename__ = "policy_versions"
    __table_args__ = (
        UniqueConstraint("policy_id", "version", name="uq_policy_version"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    policy_id: Mapped[str] = mapped_column(String(64), ForeignKey("policies.policy_id", ondelete="CASCADE"), index=True)
    version: Mapped[str] = mapped_column(String(32))
    effective_date: Mapped[date] = mapped_column(Date)
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    definition_yaml: Mapped[str] = mapped_column(Text)
    definition_json: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)


class EvaluationDecision(Base):
    __tablename__ = "evaluation_decisions"
    __table_args__ = (
        UniqueConstraint("call_id", "event_id", name="uq_decision_call_event"),
    )

    decision_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    call_id: Mapped[str] = mapped_column(String(128), ForeignKey("calls.call_id", ondelete="CASCADE"), index=True)
    event_id: Mapped[str] = mapped_column(String(128), index=True)
    speaker: Mapped[str] = mapped_column(String(16))
    candidate_text: Mapped[str] = mapped_column(Text)
    model_version: Mapped[str] = mapped_column(String(64))
    policy_bundle_version: Mapped[str] = mapped_column(String(64))
    nlp_label: Mapped[str | None] = mapped_column(String(64), nullable=True)
    nlp_confidence: Mapped[float | None] = mapped_column(Float, nullable=True)
    nlp_probabilities_json: Mapped[str] = mapped_column(Text, default="{}")
    low_confidence: Mapped[bool] = mapped_column(Boolean, default=False)
    review_recommended: Mapped[bool] = mapped_column(Boolean, default=False)
    triggered_rules_json: Mapped[str] = mapped_column(Text, default="[]")
    triggered_policies_json: Mapped[str] = mapped_column(Text, default="[]")
    policy_decision: Mapped[str] = mapped_column(String(32), index=True)
    intervention_action: Mapped[str] = mapped_column(String(32), index=True)
    final_text: Mapped[str] = mapped_column(Text)
    allowed: Mapped[bool] = mapped_column(Boolean)
    decision_reason: Mapped[str] = mapped_column(Text)
    evaluation_duration_ms: Mapped[float] = mapped_column(Float)
    latency_breakdown_json: Mapped[str] = mapped_column(Text, default="{}")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)


class AuditLog(Base):
    """Append-only immutable audit table (enforced via ORM hooks and SQLite triggers)."""

    __tablename__ = "audit_logs"
    __table_args__ = (
        UniqueConstraint("call_id", "event_id", name="uq_audit_call_event"),
    )

    audit_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    decision_id: Mapped[str] = mapped_column(String(64), ForeignKey("evaluation_decisions.decision_id", ondelete="RESTRICT"), index=True)
    event_id: Mapped[str] = mapped_column(String(128), index=True)
    call_id: Mapped[str] = mapped_column(String(128), index=True)
    timestamp: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    candidate_response: Mapped[str] = mapped_column(Text)
    model_version: Mapped[str] = mapped_column(String(64))
    policy_version: Mapped[str] = mapped_column(String(64))
    model_prediction: Mapped[str | None] = mapped_column(String(64), nullable=True)
    model_confidence: Mapped[float | None] = mapped_column(Float, nullable=True)
    triggered_rules_json: Mapped[str] = mapped_column(Text, default="[]")
    final_decision: Mapped[str] = mapped_column(String(32), index=True)
    intervention_action: Mapped[str] = mapped_column(String(32), index=True)
    evaluation_duration_ms: Mapped[float] = mapped_column(Float)
    details_json: Mapped[str] = mapped_column(Text, default="{}")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)


class RetentionRunLog(Base):
    """Append-only record of data-retention lifecycle executions."""

    __tablename__ = "retention_runs"

    run_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    executed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, index=True)
    conversation_retention_days: Mapped[int] = mapped_column(Integer)
    audit_retention_days: Mapped[int] = mapped_column(Integer)
    conversation_cutoff: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    audit_cutoff: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    events_purged: Mapped[int] = mapped_column(Integer, default=0)
    sessions_purged: Mapped[int] = mapped_column(Integer, default=0)
    calls_anonymized: Mapped[int] = mapped_column(Integer, default=0)
    audit_records_preserved: Mapped[int] = mapped_column(Integer, default=0)
    audit_records_eligible_for_archive: Mapped[int] = mapped_column(Integer, default=0)
    dry_run: Mapped[bool] = mapped_column(Boolean, default=False)
    triggered_by: Mapped[str] = mapped_column(String(64), default="manual")


# ---------------------------------------------------------------------------
# Application-layer immutability guards (I10)
# ---------------------------------------------------------------------------

@event.listens_for(AuditLog, "before_update")
def _prevent_audit_update(_mapper: object, _connection: object, _target: object) -> None:
    raise PermissionError("AuditLog records are append-only and cannot be modified.")


@event.listens_for(AuditLog, "before_delete")
def _prevent_audit_delete(_mapper: object, _connection: object, _target: object) -> None:
    raise PermissionError("AuditLog records are append-only and cannot be deleted.")


@event.listens_for(PolicyVersion, "before_update")
def _prevent_policy_version_update(_mapper: object, _connection: object, _target: object) -> None:
    raise PermissionError("PolicyVersion snapshots are immutable; create a new version instead.")


@event.listens_for(RetentionRunLog, "before_update")
def _prevent_retention_log_update(_mapper: object, _connection: object, _target: object) -> None:
    raise PermissionError("RetentionRunLog records are append-only and cannot be modified.")


@event.listens_for(RetentionRunLog, "before_delete")
def _prevent_retention_log_delete(_mapper: object, _connection: object, _target: object) -> None:
    raise PermissionError("RetentionRunLog records are append-only and cannot be deleted.")
