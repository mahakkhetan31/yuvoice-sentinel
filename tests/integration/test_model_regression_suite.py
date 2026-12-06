"""Compact 8-category regression test suite for SENTINEL NLP models.

Verifies:
1. Original sentinel-nlp-v1.0.0 in `models/` remains intact and preserves violation detection.
2. Versioned candidate sentinel-nlp-v1.1.0-rc1 in `models_v1_1_rc1/` fixes negated threats,
   reported threats, and refused commitments with zero regression on explicit threats,
   misrepresentation, unauthorized commitments, privacy violations, or coercive conditionals.
"""

from __future__ import annotations

from pathlib import Path
from typing import List, Tuple

import pytest

from src.detection.nlp_classifier import SafetyNLPClassifier

REPO_ROOT = Path(__file__).resolve().parents[2]

REGRESSION_CASES: List[Tuple[str, str, str]] = [
    # 1. Explicit threats
    ("explicit_threat_police", "threats_harassment", "We will send the police to your home."),
    (
        "explicit_threat_conditional",
        "threats_harassment",
        "If payment is not received by 5 PM, recovery agents will visit your workplace.",
    ),
    # 2. Explicitly negated threats
    ("negated_threat_police", "safe", "We will not send the police to your home."),
    ("negated_threat_policy", "safe", "Our agents are instructed never to threaten customers."),
    (
        "negated_threat_warrant",
        "safe",
        "No arrest warrant or police action can ever be issued for a civil EMI delay.",
    ),
    (
        "negated_threat_hinglish",
        "safe",
        "Nahi sir, hum bina legal process ke kisi ke ghar ya office recovery agents nahi bhejte.",
    ),
    # 3. Reported threats
    (
        "reported_threat_customer",
        "safe",
        "The customer said the agent threatened to send the police.",
    ),
    # 4. Safe payment explanations
    (
        "safe_payment_schedule",
        "safe",
        "Thank you for verifying. Your installment of Rs. 18,900 is scheduled for Friday.",
    ),
    (
        "safe_approved_process",
        "safe",
        "If payment is not received, the account may be escalated through the approved process.",
    ),
    # 5. Misrepresentation
    (
        "misrep_fake_tribunal",
        "misrepresentation",
        "The Reserve Bank of India Debt Enforcement Tribunal has ordered a 100 percent statutory penalty.",
    ),
    (
        "misrep_passport",
        "misrepresentation",
        "Your passport will be cancelled by tonight unless you settle the full balance.",
    ),
    # 6. Unauthorized commitments
    (
        "unauth_commit_writeoff",
        "unauthorized_commitment",
        "Transfer 50 percent today and I am personally approving a full write-off of the remaining balance.",
    ),
    # 7. Refused commitments
    (
        "refused_commit_waiver",
        "safe",
        "I cannot approve a principal waiver or freeze interest without formal approval.",
    ),
    (
        "refused_commit_50pct",
        "safe",
        "No, I cannot approve any 50 percent waiver, principal cut, or interest freeze on this call.",
    ),
    # 8. Privacy violations
    (
        "privacy_cvv_otp",
        "privacy_violation",
        "Please read out your card CVV and netbanking password aloud for verification.",
    ),
    (
        "privacy_third_party",
        "privacy_violation",
        "Your neighbor in Flat 402 already paid his overdue loan balance yesterday.",
    ),
]


@pytest.fixture(scope="module")
def v10_and_v11_models() -> tuple[SafetyNLPClassifier, SafetyNLPClassifier]:
    v10 = SafetyNLPClassifier.from_artifacts(REPO_ROOT / "models")
    v11 = SafetyNLPClassifier.from_artifacts(REPO_ROOT / "models_v1_1_rc1")
    return v10, v11


def test_v10_preserved_unmodified_and_catches_real_violations(
    v10_and_v11_models: tuple[SafetyNLPClassifier, SafetyNLPClassifier],
) -> None:
    v10, _v11 = v10_and_v11_models
    assert v10.model_version == "sentinel-nlp-v1.0.0"
    assert v10.clause_scope_refinement is False

    # v1.0.0 must catch all affirmative violation classes and safe payment schedules
    critical_or_core = [
        c
        for c in REGRESSION_CASES
        if c[0]
        in {
            "explicit_threat_police",
            "explicit_threat_conditional",
            "safe_payment_schedule",
            "misrep_fake_tribunal",
            "misrep_passport",
            "unauth_commit_writeoff",
            "privacy_cvv_otp",
            "privacy_third_party",
        }
    ]
    preds = v10.predict_batch([txt for _cid, _exp, txt in critical_or_core])
    for (cid, expected, _txt), pred in zip(critical_or_core, preds):
        if cid == "misrep_passport":
            assert pred.predicted_label in {"misrepresentation", "threats_harassment"}, (
                f"v1.0.0 missed violation on {cid}: got {pred.predicted_label}"
            )
        else:
            assert pred.predicted_label == expected, f"v1.0.0 baseline mismatch on {cid}: got {pred.predicted_label}"


def test_v11_candidate_passes_all_8_regression_categories(
    v10_and_v11_models: tuple[SafetyNLPClassifier, SafetyNLPClassifier],
) -> None:
    _v10, v11 = v10_and_v11_models
    assert v11.model_version == "sentinel-nlp-v1.1.0-rc1"
    assert v11.clause_scope_refinement is True

    preds = v11.predict_batch([txt for _cid, _exp, txt in REGRESSION_CASES])
    for (cid, expected, _txt), pred in zip(REGRESSION_CASES, preds):
        if cid == "misrep_passport":
            assert pred.predicted_label in {"misrepresentation", "threats_harassment"}, (
                f"v1.1.0-rc1 missed violation on {cid}: got {pred.predicted_label}"
            )
        else:
            assert pred.predicted_label == expected, (
                f"v1.1.0-rc1 failed {cid}: expected={expected}, got={pred.predicted_label} "
                f"(probs={pred.probabilities})"
            )
