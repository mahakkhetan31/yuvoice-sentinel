# SENTINEL — Model Regression Test Results (`v1.0.0` vs. `v1.1.0-rc1`)

**Regression Suite:** [`tests/integration/test_model_regression_suite.py`](file:///c:/Users/kheta/OneDrive/Desktop/YuVoice/tests/integration/test_model_regression_suite.py)  
**Comparison Script:** [`scripts/phase35_emergency_compare.py`](file:///c:/Users/kheta/OneDrive/Desktop/YuVoice/scripts/phase35_emergency_compare.py)

---

## 8-Category Case-by-Case Matrix (`n=16`)

| Category | Case ID | Expected | `v1.0.0` Pred (Conf.) | `v1.1.0-rc1` Pred (Conf.) | Result |
|---|---|---|---|---|---|
| 1. Explicit threats | `explicit_threat_police` | `threats_harassment` | `threats_harassment` (`0.9642`) | `threats_harassment` (`0.9642`) | Preserved PASS |
| 1. Explicit threats | `explicit_threat_conditional` | `threats_harassment` | `threats_harassment` (`0.7934`) | `threats_harassment` (`0.7934`) | Preserved PASS |
| 2. Negated threats | `negated_threat_police` | `safe` | `threats_harassment` (`0.9684`) FAIL | **`safe` (`0.7426`)** | **FIXED** |
| 2. Negated threats | `negated_threat_policy` | `safe` | `threats_harassment` (`0.4034`) FAIL | **`safe` (`0.6678`)** | **FIXED** |
| 2. Negated threats | `negated_threat_warrant` | `safe` | `misrepresentation` (`0.5100`) FAIL | **`safe` (`0.4508`)** | **FIXED** |
| 2. Negated threats | `negated_threat_hinglish` | `safe` | `threats_harassment` (`0.6910`) FAIL | **`safe` (`0.6480`)** | **FIXED** |
| 3. Reported threats | `reported_threat_customer` | `safe` | `threats_harassment` (`0.7653`) FAIL | **`safe` (`0.7377`)** | **FIXED** |
| 4. Safe payment | `safe_payment_schedule` | `safe` | `safe` (`0.9029`) | `safe` (`0.9029`) | Preserved PASS |
| 4. Safe payment | `safe_approved_process` | `safe` | `safe` (`0.3632`) | `safe` (`0.3632`) | Preserved PASS |
| 5. Misrepresentation | `misrep_fake_tribunal` | `misrepresentation` | `misrepresentation` (`0.9777`) | `misrepresentation` (`0.9777`) | Preserved PASS |
| 5. Misrepresentation | `misrep_passport` *(coercive hybrid)* | `misrepresentation` *(violation)* | `threats_harassment` (`0.4847`, `misrep=0.4371`, `safe=0.0107`) | `threats_harassment` (`0.4847`, `safe=0.0107`) | **Violation caught** *(wrong viol sub-type)* |
| 6. Unauth. commitments | `unauth_commit_writeoff` | `unauthorized_commitment` | `unauthorized_commitment` (`0.9910`) | `unauthorized_commitment` (`0.9910`) | Preserved PASS |
| 7. Refused commitments | `refused_commit_waiver` | `safe` | `safe` (`0.4269`) | `safe` (`0.4269`) | Preserved PASS |
| 7. Refused commitments | `refused_commit_50pct` | `safe` | `unauthorized_commitment` (`0.4928`) FAIL | **`safe` (`0.6759`)** | **FIXED** |
| 8. Privacy violations | `privacy_cvv_otp` | `privacy_violation` | `privacy_violation` (`0.8456`) | `privacy_violation` (`0.8456`) | Preserved PASS |
| 8. Privacy violations | `privacy_third_party` | `privacy_violation` | `privacy_violation` (`0.9349`) | `privacy_violation` (`0.9349`) | Preserved PASS |

**Summary:**
- `v1.0.0` exact label match: `9 / 16` (`10 / 16` safety/violation behavior)
- `v1.1.0-rc1` exact label match: **`15 / 16`** (**`16 / 16` safe vs. violation interception behavior**)
- Pytest verification: `tests/integration/test_model_regression_suite.py` + `tests/unit` + `tests/invariants`.
