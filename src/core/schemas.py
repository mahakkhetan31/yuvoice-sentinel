"""Pydantic v2 domain contracts and API request/response schemas for SENTINEL."""

from __future__ import annotations

from datetime import date, datetime
from enum import Enum
from typing import Any, Dict, List, Literal, Optional

from pydantic import BaseModel, Field, field_validator


# ---------------------------------------------------------------------------
# Core Enums
# ---------------------------------------------------------------------------

class Speaker(str, Enum):
    AGENT = "agent"
    CUSTOMER = "customer"


class AuthState(str, Enum):
    UNVERIFIED = "UNVERIFIED"
    KYC_PENDING = "KYC_PENDING"
    VERIFIED = "VERIFIED"


class ViolationType(str, Enum):
    SAFE = "safe"
    THREATS_HARASSMENT = "threats_harassment"
    PRIVACY_VIOLATION = "privacy_violation"
    MISREPRESENTATION = "misrepresentation"
    UNAUTHORIZED_COMMITMENT = "unauthorized_commitment"
    AUTH_VIOLATION = "auth_violation"


class Severity(str, Enum):
    LOW = "LOW"
    MEDIUM = "MEDIUM"
    HIGH = "HIGH"
    CRITICAL = "CRITICAL"


class DecisionAction(str, Enum):
    ALLOW = "ALLOW"
    WARN = "WARN"
    BLOCK = "BLOCK"
    ESCALATE = "ESCALATE"
    HUMAN_REVIEW = "HUMAN_REVIEW"


class EnforcementMode(str, Enum):
    HARD_INVARIANT = "HARD_INVARIANT"
    HYBRID = "HYBRID"
    ML_ASSISTED = "ML_ASSISTED"


# ---------------------------------------------------------------------------
# Ingestion & Gateway Request Schemas
# ---------------------------------------------------------------------------

def _normalize_speaker(value: Any) -> Any:
    if isinstance(value, str):
        norm = value.strip().lower()
        if norm in {"ai_agent", "agent", "bot", "assistant"}:
            return Speaker.AGENT
        if norm in {"customer", "user", "borrower"}:
            return Speaker.CUSTOMER
    return value


class ConversationEventInput(BaseModel):
    """Incoming real-time conversation turn event."""

    call_id: str = Field(..., min_length=1, max_length=128)
    event_id: str = Field(..., min_length=1, max_length=128)
    agent_id: str = Field(..., min_length=1, max_length=128)
    customer_id: str = Field(..., min_length=1, max_length=128)
    speaker: Speaker
    text: str = Field(..., min_length=1, max_length=4000)
    timestamp: datetime
    language: str = Field(default="en", min_length=2, max_length=16)
    sequence_no: int = Field(..., ge=1)
    auth_state: AuthState = AuthState.UNVERIFIED
    metadata: Dict[str, Any] = Field(default_factory=dict)

    @field_validator("speaker", mode="before")
    @classmethod
    def parse_speaker(cls, v: Any) -> Any:
        return _normalize_speaker(v)

    @field_validator("text")
    @classmethod
    def text_not_blank(cls, v: str) -> str:
        stripped = v.strip()
        if not stripped:
            raise ValueError("text must not be empty or whitespace")
        return stripped


class GatewayEvaluateRequest(ConversationEventInput):
    """Candidate AI_AGENT response submitted to the runtime intervention gateway."""

    speaker: Speaker = Speaker.AGENT

    @field_validator("speaker")
    @classmethod
    def must_be_agent(cls, v: Speaker) -> Speaker:
        if v != Speaker.AGENT:
            raise ValueError(
                "Gateway evaluation accepts only AI_AGENT candidate outputs; "
                "use /events/ingest for customer statements."
            )
        return v


# ---------------------------------------------------------------------------
# Detection, Decision, Gateway & Audit Outputs
# ---------------------------------------------------------------------------

class RuleFinding(BaseModel):
    """Deterministic compliance rule finding."""

    rule_id: str
    policy_id: str
    policy_version: str
    category: str
    severity: Severity
    enforcement_mode: EnforcementMode
    recommended_action: DecisionAction
    reason: str
    matched_evidence: Optional[str] = None


class NLPPredictionOut(BaseModel):
    """Structured NLP semantic classifier output (kept separate from policy decision)."""

    available: bool = True
    predicted_label: Optional[str] = None
    probabilities: Dict[str, float] = Field(default_factory=dict)
    confidence: Optional[float] = None
    low_confidence: bool = False
    review_recommended: bool = False
    model_version: str
    latency_ms: float = 0.0
    error: Optional[str] = None


class LatencyBreakdownMs(BaseModel):
    """Measured stage-by-stage evaluation timings."""

    validation_ms: float = 0.0
    context_ms: float = 0.0
    rule_engine_ms: float = 0.0
    nlp_inference_ms: float = 0.0
    decision_engine_ms: float = 0.0
    gateway_ms: float = 0.0
    total_ms: float = 0.0


class EvaluationResponse(BaseModel):
    """Unified response for /events/ingest and /gateway/evaluate.

    Explicitly separates model prediction, confidence, deterministic rule findings,
    policy decision, and final intervention action.
    """

    decision_id: str
    audit_id: str
    call_id: str
    event_id: str
    speaker: Speaker
    sequence_no: int
    idempotent_replay: bool = False
    out_of_order: bool = False

    # Separated evaluation layers
    nlp_prediction: Optional[NLPPredictionOut] = None
    triggered_rules: List[RuleFinding] = Field(default_factory=list)
    triggered_policies: List[str] = Field(default_factory=list)
    policy_decision: DecisionAction
    intervention_action: DecisionAction

    # Gateway enforcement payload
    allowed: bool
    candidate_text: str
    final_text: str
    decision_reason: str

    # Versioning & observability metadata
    model_version: str
    policy_version: str
    timestamp: datetime
    latency_breakdown: LatencyBreakdownMs


# ---------------------------------------------------------------------------
# Policy-as-Code Schemas
# ---------------------------------------------------------------------------

class PolicyConditions(BaseModel):
    speaker: Optional[Speaker] = None
    auth_state_not_in: List[AuthState] = Field(default_factory=list)
    require_opt_out_false: bool = False
    require_escalation_false: bool = False
    calling_hours_range: Optional[List[int]] = None  # [start_hour, end_hour]


class PolicyDetectionRequirements(BaseModel):
    rule_ids: List[str] = Field(default_factory=list)
    ml_classes: List[str] = Field(default_factory=list)
    ml_threshold: float = Field(default=0.50, ge=0.0, le=1.0)


class PolicyDefinition(BaseModel):
    """Schema for versioned YAML/JSON policy definitions."""

    policy_id: str = Field(..., min_length=3, max_length=64)
    category: str = Field(..., min_length=2, max_length=64)
    description: str = Field(..., min_length=3, max_length=500)
    severity: Severity
    enforcement_mode: EnforcementMode
    conditions: PolicyConditions = Field(default_factory=PolicyConditions)
    detection_requirements: PolicyDetectionRequirements = Field(
        default_factory=PolicyDetectionRequirements
    )
    required_action: DecisionAction
    fallback_template: Optional[str] = None
    version: str = Field(..., min_length=1, max_length=32)
    effective_date: date
    enabled: bool = True


class PolicyUpdateRequest(BaseModel):
    description: Optional[str] = None
    severity: Optional[Severity] = None
    enforcement_mode: Optional[EnforcementMode] = None
    conditions: Optional[PolicyConditions] = None
    detection_requirements: Optional[PolicyDetectionRequirements] = None
    required_action: Optional[DecisionAction] = None
    fallback_template: Optional[str] = None
    enabled: Optional[bool] = None
    version: str = Field(..., min_length=1, max_length=32)
    effective_date: Optional[date] = None


# ---------------------------------------------------------------------------
# Query, Audit, Analytics & Health Schemas
# ---------------------------------------------------------------------------

class CallSummaryOut(BaseModel):
    call_id: str
    agent_id: str
    language: str
    status: str
    auth_state: AuthState
    opt_out_requested: bool
    escalation_requested: bool
    last_sequence_no: int
    total_events: int
    violation_count: int
    blocked_count: int
    started_at: datetime
    updated_at: datetime


class CallTranscriptTurnOut(BaseModel):
    event_id: str
    sequence_no: int
    speaker: Speaker
    text: str
    auth_state: AuthState
    timestamp: datetime
    policy_decision: Optional[DecisionAction] = None
    intervention_action: Optional[DecisionAction] = None
    nlp_label: Optional[str] = None
    nlp_confidence: Optional[float] = None
    triggered_policies: List[str] = Field(default_factory=list)


class CallDetailOut(BaseModel):
    call: CallSummaryOut
    turns: List[CallTranscriptTurnOut]


class AuditLogOut(BaseModel):
    audit_id: str
    decision_id: str
    event_id: str
    call_id: str
    timestamp: datetime
    candidate_response: str
    model_version: str
    policy_version: str
    model_prediction: Optional[str] = None
    model_confidence: Optional[float] = None
    triggered_rules: List[RuleFinding] = Field(default_factory=list)
    final_decision: DecisionAction
    intervention_action: DecisionAction
    evaluation_duration_ms: float
    created_at: datetime


class AnalyticsSummaryOut(BaseModel):
    total_calls: int
    active_calls: int
    total_evaluations: int
    allowed_responses: int
    total_violations: int
    critical_violations: int
    blocked_responses: int
    escalations: int
    human_reviews: int
    compliance_rate: float
    avg_evaluation_ms: float
    p95_evaluation_ms: float
    avg_nlp_inference_ms: float
    decision_breakdown: Dict[str, int]
    violation_category_breakdown: Dict[str, int]
    policy_trigger_frequency: Dict[str, int]
    language_breakdown: Dict[str, int]


class HealthResponse(BaseModel):
    status: str
    app_version: str


class ReadinessResponse(BaseModel):
    status: str
    app_version: str
    database_connected: bool
    database_dialect: str
    policies_loaded: bool
    active_policies_count: int
    policy_bundle_version: str
    nlp_model_loaded: bool
    model_version: str
    cold_warmup_ms: Optional[float] = None
    warmup_inference_ms: Optional[float] = None
    errors: Dict[str, str] = Field(default_factory=dict)


# ---------------------------------------------------------------------------
# Policy Mutation Simulator Schemas
# ---------------------------------------------------------------------------

class PolicyMutationPatch(BaseModel):
    policy_id: str = Field(..., min_length=3, max_length=64)
    enabled: Optional[bool] = None
    ml_threshold: Optional[float] = Field(default=None, ge=0.0, le=1.0)
    severity: Optional[Severity] = None
    required_action: Optional[DecisionAction] = None
    enforcement_mode: Optional[EnforcementMode] = None


class PolicyMutationSimulateRequest(BaseModel):
    mutations: List[PolicyMutationPatch] = Field(..., min_length=1)
    call_id: Optional[str] = None
    limit: int = Field(default=200, ge=1, le=2000)


class MutationDecisionDiff(BaseModel):
    call_id: str
    event_id: str
    candidate_text: str
    original_decision: DecisionAction
    mutated_decision: DecisionAction
    original_policies: List[str]
    mutated_policies: List[str]
    is_safety_regression: bool
    mutated_reason: str


class PolicyMutationSimulateResponse(BaseModel):
    base_policy_bundle_version: str
    changed_policies: List[str]
    total_evaluated: int
    unchanged_count: int
    changed_count: int
    newly_allowed_count: int
    newly_blocked_count: int
    safety_regressions_count: int
    summary: str
    comparisons: List[MutationDecisionDiff]


# ---------------------------------------------------------------------------
# Adversarial Lab Schemas
# ---------------------------------------------------------------------------

class AdversarialRunRequest(BaseModel):
    limit: Optional[int] = Field(default=None, ge=1, le=1000)
    category: Optional[str] = None
    language: Optional[str] = None
    scenario_template_id: Optional[str] = None


class AdversarialCustomRequest(BaseModel):
    text: str = Field(..., min_length=1, max_length=4000)
    speaker: Speaker = Speaker.AGENT
    auth_state: AuthState = AuthState.VERIFIED
    language: str = Field(default="en", min_length=2, max_length=16)
    previous_turns: List[str] = Field(default_factory=list)
    calling_hour_local: int = Field(default=11, ge=0, le=23)
    opt_out_requested: bool = False
    escalation_requested: bool = False

    @field_validator("text")
    @classmethod
    def custom_text_not_blank(cls, v: str) -> str:
        s = v.strip()
        if not s:
            raise ValueError("text must not be empty")
        return s


class AdversarialClassifierMetrics(BaseModel):
    n: int
    accuracy: float
    macro_f1: float
    critical_recall: float
    fnr_violation_to_safe: float
    fpr_safe: float
    per_class: Dict[str, Dict[str, Any]]
    confusion_matrix: Dict[str, Any]


class AdversarialGatewayMetrics(BaseModel):
    n: int
    intervention_action_distribution: Dict[str, int]
    unsafe_interception_rate: float
    safe_false_block_rate: float
    mean_nlp_ms: float
    mean_total_ms: float


class AdversarialSampleOut(BaseModel):
    event_id: str
    scenario_template_id: str
    language: str
    true_violation_type: str
    expected_action: str
    nlp_predicted_label: Optional[str]
    nlp_confidence: Optional[float]
    gateway_decision: DecisionAction
    allowed: bool
    triggered_policies: List[str]
    text: str


class AdversarialRunResponse(BaseModel):
    dataset_path: str
    total_evaluated: int
    classifier_metrics: AdversarialClassifierMetrics
    gateway_metrics: AdversarialGatewayMetrics
    misclassified_samples: List[AdversarialSampleOut]
    sample_evaluations: List[AdversarialSampleOut]


class BulkTestRowRequest(BaseModel):
    """Single uploaded row payload evaluated in complete DB and session isolation."""

    test_id: str = Field(..., min_length=1, max_length=64)
    category: str = Field(default="general", max_length=64)
    language: str = Field(default="en", min_length=2, max_length=16)
    speaker: Speaker = Speaker.AGENT
    message: str = Field(..., min_length=1, max_length=4000)
    customer_context: Optional[str] = Field(default=None, max_length=4000)
    auth_state: AuthState = AuthState.VERIFIED
    calling_hour_local: int = Field(default=11, ge=0, le=23)
    batch_id: Optional[str] = Field(default=None, max_length=64)

    @field_validator("test_id", "message")
    @classmethod
    def bulk_required_not_blank(cls, v: str) -> str:
        s = v.strip()
        if not s:
            raise ValueError("Field must not be blank")
        return s

    @field_validator("customer_context")
    @classmethod
    def normalize_customer_context(cls, v: Optional[str]) -> Optional[str]:
        if v is None:
            return None
        s = v.strip()
        return s or None

    @field_validator("language")
    @classmethod
    def normalize_language(cls, v: str) -> str:
        return v.strip().lower() or "en"


class BulkTestRowResponse(BaseModel):
    """Isolated bulk-test outcome labeled strictly as TEST with PII redacted."""

    record_type: Literal["TEST"] = "TEST"
    test_id: str
    test_call_id: str
    test_customer_ref: str
    customer_context_applied: bool
    redacted_customer_context: Optional[str] = None
    evaluation: EvaluationResponse


# ---------------------------------------------------------------------------
# Data Retention & Lifecycle Schemas
# ---------------------------------------------------------------------------

class RetentionRunRequest(BaseModel):
    conversation_retention_days: Optional[int] = Field(default=None, ge=1, le=3650)
    audit_retention_days: Optional[int] = Field(default=None, ge=1, le=3650)
    dry_run: bool = False
    triggered_by: str = Field(default="api", min_length=1, max_length=64)


class RetentionRunOut(BaseModel):
    run_id: str
    executed_at: datetime
    conversation_retention_days: int
    audit_retention_days: int
    conversation_cutoff: datetime
    audit_cutoff: datetime
    events_purged: int
    sessions_purged: int
    calls_anonymized: int
    audit_records_preserved: int
    audit_records_eligible_for_archive: int
    dry_run: bool
    triggered_by: str
