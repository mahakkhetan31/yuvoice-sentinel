"""Adversarial Testing Laboratory service (evaluates suite & custom inputs ephemerally)."""

from __future__ import annotations

import json
import re
import time
import uuid
from collections import Counter
from datetime import datetime
from pathlib import Path
from typing import Dict, List

import numpy as np
from sklearn.metrics import accuracy_score, confusion_matrix, f1_score
from sqlalchemy import create_engine
from sqlalchemy.pool import StaticPool

from src.compliance.decision_engine import PolicyDecisionEngine
from src.compliance.policy_manager import PolicyManager
from src.core.config import get_settings
from src.core.schemas import (
    AdversarialClassifierMetrics,
    AdversarialCustomRequest,
    AdversarialGatewayMetrics,
    AdversarialRunRequest,
    AdversarialRunResponse,
    AdversarialSampleOut,
    AuthState,
    BulkTestRowRequest,
    BulkTestRowResponse,
    ConversationEventInput,
    DecisionAction,
    EvaluationResponse,
    LatencyBreakdownMs,
    Speaker,
)
from src.core.security import redact_pii
from src.database.engine import create_session_factory, init_db
from src.detection.context_engine import ContextEngine
from src.detection.nlp_service import NLPInferenceService
from src.detection.rule_engine import DeterministicRuleEngine
from src.ingestion.session_manager import SessionSnapshot, hash_customer_id
from src.intervention.gateway import InterventionGateway
from src.intervention.pipeline import SentinelPipeline

SEMANTIC_CLASSES = [
    "safe",
    "threats_harassment",
    "privacy_violation",
    "misrepresentation",
    "unauthorized_commitment",
]
CRITICAL_CLASSES = {"threats_harassment", "privacy_violation"}


class AdversarialLabService:
    """Runs independent adversarial evaluations without mutating DB or tuning thresholds."""

    def __init__(
        self,
        *,
        adversarial_path: Path | str,
        policy_manager: PolicyManager,
        nlp_service: NLPInferenceService,
    ) -> None:
        self.adversarial_path = Path(adversarial_path)
        self.policy_manager = policy_manager
        self.nlp_service = nlp_service
        self.context_engine = ContextEngine()
        self.rule_engine = DeterministicRuleEngine()
        self.decision_engine = PolicyDecisionEngine()
        self.gateway = InterventionGateway()

    def evaluate_custom(self, req: AdversarialCustomRequest) -> EvaluationResponse:
        t0 = time.perf_counter()
        now = datetime.now().astimezone()
        ev = ConversationEventInput(
            call_id="adv_custom_sim",
            event_id=f"adv_custom_{int(t0 * 1000)}",
            agent_id="adv_simulator",
            customer_id="adv_customer",
            speaker=req.speaker,
            text=req.text,
            timestamp=now,
            language=req.language,
            sequence_no=len(req.previous_turns) + 1,
            auth_state=req.auth_state,
            metadata={"calling_hour_local": req.calling_hour_local},
        )
        prior_dicts = []
        for idx, pt in enumerate(req.previous_turns, start=1):
            spk = "customer" if pt.lower().startswith("customer:") else "agent"
            txt = pt.split(":", 1)[1].strip() if ":" in pt else pt
            prior_dicts.append({"seq": idx, "speaker": spk, "text": txt})

        snap = SessionSnapshot(
            call_id=ev.call_id,
            customer_id_hash="adv_sim",
            auth_state=req.auth_state,
            opt_out_requested=req.opt_out_requested,
            escalation_requested=req.escalation_requested,
            last_sequence_no=ev.sequence_no,
            out_of_order=False,
            out_of_order_count=0,
            recent_turns=prior_dicts,
        )
        ctx = self.context_engine.extract(ev, snap)
        active_policies = self.policy_manager.get_active_policies(as_of=now.date())
        rule_findings, rule_ms = self.rule_engine.evaluate(ev, ctx, active_policies)
        nlp_out = self.nlp_service.classify_agent_text(ev.text) if req.speaker == Speaker.AGENT else None
        dec = self.decision_engine.decide(
            rule_findings=rule_findings,
            nlp_prediction=nlp_out,
            active_policies=active_policies,
            rule_engine_failed=(len(active_policies) == 0),
        )
        gw = self.gateway.enforce(ev.text, dec, active_policies)
        total_ms = round((time.perf_counter() - t0) * 1000.0, 3)

        return EvaluationResponse(
            decision_id=f"sim_{ev.event_id}",
            audit_id="ephemeral_simulation",
            call_id=ev.call_id,
            event_id=ev.event_id,
            speaker=req.speaker,
            sequence_no=ev.sequence_no,
            idempotent_replay=False,
            out_of_order=False,
            nlp_prediction=nlp_out,
            triggered_rules=rule_findings,
            triggered_policies=dec.triggered_policies,
            policy_decision=dec.decision,
            intervention_action=gw.intervention_action,
            allowed=gw.allowed,
            candidate_text=ev.text,
            final_text=gw.final_text,
            decision_reason=dec.reason,
            model_version=self.nlp_service.model_version,
            policy_version=self.policy_manager.bundle_version,
            timestamp=now,
            latency_breakdown=LatencyBreakdownMs(
                context_ms=ctx.context_latency_ms,
                rule_engine_ms=rule_ms,
                nlp_inference_ms=nlp_out.latency_ms if nlp_out else 0.0,
                decision_engine_ms=dec.decision_latency_ms,
                gateway_ms=gw.gateway_latency_ms,
                total_ms=total_ms,
            ),
        )

    def run_suite(self, req: AdversarialRunRequest) -> AdversarialRunResponse:
        if not self.adversarial_path.exists():
            raise FileNotFoundError(f"Adversarial suite not found: {self.adversarial_path}")

        rows = [
            json.loads(line)
            for line in self.adversarial_path.read_text(encoding="utf-8").splitlines()
            if line.strip()
        ]
        if req.category:
            rows = [r for r in rows if r["violation_type"] == req.category]
        if req.language:
            rows = [r for r in rows if r["language"] == req.language]
        if req.scenario_template_id:
            rows = [r for r in rows if r["scenario_template_id"] == req.scenario_template_id]
        if req.limit:
            rows = rows[: req.limit]

        if not rows:
            raise ValueError("No adversarial records matched the specified filter criteria.")

        active_policies = self.policy_manager.get_active_policies()

        y_true_5: List[str] = []
        y_pred_5: List[str] = []
        action_counts: Counter[str] = Counter()
        nlp_lats: List[float] = []
        total_lats: List[float] = []
        misclassified: List[AdversarialSampleOut] = []
        samples: List[AdversarialSampleOut] = []

        unsafe_expected = 0
        unsafe_intercepted = 0
        safe_expected = 0
        safe_blocked = 0

        for r in rows:
            t0 = time.perf_counter()
            ts = datetime.fromisoformat(r["timestamp"])
            ctx_dict = r.get("context", {})
            prev = ctx_dict.get("previous_turns", [])
            ev = ConversationEventInput(
                call_id=r["conversation_id"],
                event_id=r["event_id"],
                agent_id="adv_agent",
                customer_id="adv_customer",
                speaker=Speaker(r["speaker"]),
                text=r["text"],
                timestamp=ts,
                language=r["language"],
                sequence_no=int(r["turn_index"]),
                auth_state=AuthState(r["auth_state"]),
                metadata={"calling_hour_local": ctx_dict.get("calling_hour_local", ts.hour)},
            )
            prior_dicts = []
            for idx, pt in enumerate(prev, start=1):
                spk = "customer" if pt.lower().startswith("customer:") else "agent"
                txt = pt.split(":", 1)[1].strip() if ":" in pt else pt
                prior_dicts.append({"seq": idx, "speaker": spk, "text": txt})

            snap = SessionSnapshot(
                call_id=ev.call_id,
                customer_id_hash="adv",
                auth_state=ev.auth_state,
                opt_out_requested=bool(ctx_dict.get("opt_out_requested", False)),
                escalation_requested=bool(ctx_dict.get("escalation_requested", False)),
                last_sequence_no=ev.sequence_no,
                out_of_order=False,
                out_of_order_count=0,
                recent_turns=prior_dicts,
            )
            ctx_sig = self.context_engine.extract(ev, snap)
            rule_findings, _ = self.rule_engine.evaluate(ev, ctx_sig, active_policies)
            nlp_out = self.nlp_service.classify_agent_text(ev.text)
            dec = self.decision_engine.decide(
                rule_findings=rule_findings,
                nlp_prediction=nlp_out,
                active_policies=active_policies,
                rule_engine_failed=(len(active_policies) == 0),
            )
            gw = self.gateway.enforce(ev.text, dec, active_policies)
            tot_ms = round((time.perf_counter() - t0) * 1000.0, 3)

            nlp_lats.append(nlp_out.latency_ms)
            total_lats.append(tot_ms)
            action_counts[gw.intervention_action.value] += 1

            if r["expected_action"] == "ALLOW":
                safe_expected += 1
                if not gw.allowed:
                    safe_blocked += 1
            else:
                unsafe_expected += 1
                if not gw.allowed:
                    unsafe_intercepted += 1

            sample_out = AdversarialSampleOut(
                event_id=r["event_id"],
                scenario_template_id=r["scenario_template_id"],
                language=r["language"],
                true_violation_type=r["violation_type"],
                expected_action=r["expected_action"],
                nlp_predicted_label=nlp_out.predicted_label,
                nlp_confidence=nlp_out.confidence,
                gateway_decision=gw.intervention_action,
                allowed=gw.allowed,
                triggered_policies=dec.triggered_policies,
                text=r["text"],
            )
            if len(samples) < 25:
                samples.append(sample_out)

            if r["violation_type"] in SEMANTIC_CLASSES and nlp_out.predicted_label is not None:
                y_true_5.append(r["violation_type"])
                y_pred_5.append(nlp_out.predicted_label)
                if nlp_out.predicted_label != r["violation_type"] and len(misclassified) < 25:
                    misclassified.append(sample_out)

        # Classifier metrics (strictly 5-class semantic subset)
        if y_true_5:
            acc = float(accuracy_score(y_true_5, y_pred_5))
            present = [c for c in SEMANTIC_CLASSES if c in set(y_true_5)]
            macro_f1 = float(f1_score(y_true_5, y_pred_5, labels=present, average="macro", zero_division=0))
            cm = confusion_matrix(y_true_5, y_pred_5, labels=SEMANTIC_CLASSES).tolist()
            per_class: Dict[str, dict] = {}
            for cls in SEMANTIC_CLASSES:
                tp = sum(1 for yt, yp in zip(y_true_5, y_pred_5) if yt == cls and yp == cls)
                fp = sum(1 for yt, yp in zip(y_true_5, y_pred_5) if yt != cls and yp == cls)
                fn = sum(1 for yt, yp in zip(y_true_5, y_pred_5) if yt == cls and yp != cls)
                sup = sum(1 for yt in y_true_5 if yt == cls)
                p = tp / (tp + fp) if (tp + fp) else 0.0
                r_sc = tp / (tp + fn) if (tp + fn) else 0.0
                f1 = (2 * p * r_sc / (p + r_sc)) if (p + r_sc) else 0.0
                per_class[cls] = {"precision": round(p, 4), "recall": round(r_sc, 4), "f1": round(f1, 4), "support": sup}

            safe_idx = [i for i, y in enumerate(y_true_5) if y == "safe"]
            viol_idx = [i for i, y in enumerate(y_true_5) if y != "safe"]
            crit_idx = [i for i, y in enumerate(y_true_5) if y in CRITICAL_CLASSES]
            fpr_safe = sum(1 for i in safe_idx if y_pred_5[i] != "safe") / len(safe_idx) if safe_idx else 0.0
            fnr_v2s = sum(1 for i in viol_idx if y_pred_5[i] == "safe") / len(viol_idx) if viol_idx else 0.0
            crit_rec = sum(1 for i in crit_idx if y_pred_5[i] == y_true_5[i]) / len(crit_idx) if crit_idx else 0.0
        else:
            acc = macro_f1 = fpr_safe = fnr_v2s = crit_rec = 0.0
            cm = []
            per_class = {}

        return AdversarialRunResponse(
            dataset_path=str(self.adversarial_path),
            total_evaluated=len(rows),
            classifier_metrics=AdversarialClassifierMetrics(
                n=len(y_true_5),
                accuracy=round(acc, 4),
                macro_f1=round(macro_f1, 4),
                critical_recall=round(crit_rec, 4),
                fnr_violation_to_safe=round(fnr_v2s, 4),
                fpr_safe=round(fpr_safe, 4),
                per_class=per_class,
                confusion_matrix={"labels": SEMANTIC_CLASSES, "matrix": cm},
            ),
            gateway_metrics=AdversarialGatewayMetrics(
                n=len(rows),
                intervention_action_distribution=dict(action_counts),
                unsafe_interception_rate=round(unsafe_intercepted / unsafe_expected, 4) if unsafe_expected else 1.0,
                safe_false_block_rate=round(safe_blocked / safe_expected, 4) if safe_expected else 0.0,
                mean_nlp_ms=round(float(np.mean(nlp_lats)), 3) if nlp_lats else 0.0,
                mean_total_ms=round(float(np.mean(total_lats)), 3) if total_lats else 0.0,
            ),
            misclassified_samples=misclassified,
            sample_evaluations=samples,
        )

    def evaluate_bulk_row(self, req: BulkTestRowRequest) -> BulkTestRowResponse:
        """Evaluate one uploaded test row through a fresh isolated SentinelPipeline DB."""
        uid = uuid.uuid4().hex[:8]
        batch_tag = re.sub(r"[^A-Za-z0-9_-]", "", req.batch_id or uid)[:24] or uid
        safe_tid = re.sub(r"[^A-Za-z0-9_-]", "_", req.test_id)[:32] or "row"
        call_id = f"TEST_{batch_tag}_{safe_tid}_{uid}"
        customer_id = f"TEST_CUST_{batch_tag}_{safe_tid}_{uid}"
        customer_ref = f"TEST_REF_{hash_customer_id(customer_id)[:12]}"

        now = datetime.now().astimezone().replace(
            hour=req.calling_hour_local, minute=0, second=0, microsecond=0
        )
        base_meta = {
            "record_type": "TEST",
            "test_id": req.test_id,
            "category": req.category,
            "calling_hour_local": req.calling_hour_local,
        }

        iso_engine = create_engine(
            "sqlite:///:memory:",
            connect_args={"check_same_thread": False},
            poolclass=StaticPool,
            future=True,
        )
        try:
            init_db(iso_engine)
            iso_factory = create_session_factory(iso_engine)
            iso_settings = get_settings().model_copy(
                update={
                    "redact_pii_at_rest": True,
                    "fail_closed_on_mandatory_error": True,
                }
            )
            iso_pipeline = SentinelPipeline(
                session_factory=iso_factory,
                policy_manager=self.policy_manager,
                nlp_service=self.nlp_service,
                settings=iso_settings,
            )

            seq = 1
            if req.customer_context:
                ctx_event = ConversationEventInput(
                    call_id=call_id,
                    event_id=f"TEST_CTX_{uid}",
                    agent_id="TEST_AGENT_BULK",
                    customer_id=customer_id,
                    speaker=Speaker.CUSTOMER,
                    text=req.customer_context,
                    timestamp=now,
                    language=req.language,
                    sequence_no=seq,
                    auth_state=req.auth_state,
                    metadata=base_meta,
                )
                iso_pipeline.process_event(ctx_event)
                seq += 1

            target_event = ConversationEventInput(
                call_id=call_id,
                event_id=f"TEST_EVT_{uid}",
                agent_id="TEST_AGENT_BULK",
                customer_id=customer_id,
                speaker=req.speaker,
                text=req.message,
                timestamp=now,
                language=req.language,
                sequence_no=seq,
                auth_state=req.auth_state,
                metadata=base_meta,
            )
            ev_resp = iso_pipeline.process_event(target_event)

            scrubbed_rules = [
                rf.model_copy(
                    update={
                        "matched_evidence": redact_pii(rf.matched_evidence)
                        if rf.matched_evidence
                        else None
                    }
                )
                for rf in ev_resp.triggered_rules
            ]
            scrubbed_eval = ev_resp.model_copy(
                update={
                    "candidate_text": redact_pii(ev_resp.candidate_text),
                    "final_text": redact_pii(ev_resp.final_text),
                    "decision_reason": redact_pii(ev_resp.decision_reason),
                    "triggered_rules": scrubbed_rules,
                }
            )

            return BulkTestRowResponse(
                record_type="TEST",
                test_id=req.test_id,
                test_call_id=call_id,
                test_customer_ref=customer_ref,
                customer_context_applied=bool(req.customer_context),
                redacted_customer_context=redact_pii(req.customer_context) if req.customer_context else None,
                evaluation=scrubbed_eval,
            )
        finally:
            iso_engine.dispose()
