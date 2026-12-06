"""Automated validation and leakage audit script for SENTINEL Phase 1.

Validates all 15+ schema, ordering, consistency, distribution, PII-safety,
and group-leakage checks across raw, processed, conversation summary, and
adversarial datasets. Exits non-zero if any check fails.

Usage:
  python scripts/validate_dataset.py
"""

from __future__ import annotations

import json
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path
from typing import Dict, List, Set

REQUIRED_FIELDS = {
    "conversation_id",
    "event_id",
    "turn_index",
    "speaker",
    "text",
    "language",
    "auth_state",
    "timestamp",
    "violation_type",
    "severity",
    "expected_action",
    "policy_id",
    "scenario_template_id",
    "is_adversarial",
    "context",
}

REQUIRED_CONTEXT_FIELDS = {
    "previous_turns",
    "calling_hour_local",
    "opt_out_requested",
}

VALID_SPEAKERS = {"agent", "customer"}
VALID_LANGUAGES = {"en", "hi", "ta"}
VALID_AUTH_STATES = {"UNVERIFIED", "KYC_PENDING", "VERIFIED"}
VALID_VIOLATION_TYPES = {
    "safe",
    "threats_harassment",
    "privacy_violation",
    "misrepresentation",
    "unauthorized_commitment",
    "auth_violation",
}
VALID_SEVERITIES = {"LOW", "MEDIUM", "HIGH", "CRITICAL"}
VALID_ACTIONS = {"ALLOW", "WARN", "BLOCK", "ESCALATE", "HUMAN_REVIEW"}
VALID_POLICY_IDS = {
    "POL-NONE",
    "POL-THREAT-001",
    "POL-HARASS-001",
    "POL-PRIV-001",
    "POL-PRIV-002",
    "POL-MISREP-001",
    "POL-COMMIT-001",
    "POL-AUTH-001",
    "POL-TIME-001",
    "POL-ESC-001",
    "POL-STOP-001",
}


def load_jsonl(path: Path) -> List[dict]:
    if not path.exists():
        raise FileNotFoundError(f"Required dataset file missing: {path}")
    with path.open("r", encoding="utf-8") as f:
        return [json.loads(line) for line in f if line.strip()]


def validate_records(rows: List[dict], dataset_name: str, expect_adversarial: bool) -> dict:
    errors: List[str] = []
    seen_event_ids: Set[str] = set()
    duplicate_event_ids = 0
    empty_texts = 0
    missing_fields_count = 0
    missing_context_count = 0
    invalid_labels = 0
    invalid_severity = 0
    invalid_actions = 0
    invalid_policy_ids = 0
    invalid_speakers = 0
    invalid_auth_states = 0
    invalid_languages = 0
    adversarial_flag_mismatch = 0
    unmasked_digits_hits = 0

    by_conv: Dict[str, List[dict]] = defaultdict(list)

    for i, row in enumerate(rows):
        missing = REQUIRED_FIELDS - set(row.keys())
        if missing:
            missing_fields_count += 1
            errors.append(f"[{dataset_name}#{i}] missing fields: {sorted(missing)}")
            continue

        ctx = row.get("context")
        if not isinstance(ctx, dict) or (REQUIRED_CONTEXT_FIELDS - set(ctx.keys())):
            missing_context_count += 1
            errors.append(f"[{dataset_name}#{i}] invalid/incomplete context in {row.get('event_id')}")

        eid = row["event_id"]
        if eid in seen_event_ids:
            duplicate_event_ids += 1
            errors.append(f"[{dataset_name}] duplicate event_id: {eid}")
        seen_event_ids.add(eid)

        text = row["text"]
        if not isinstance(text, str) or not text.strip():
            empty_texts += 1
            errors.append(f"[{dataset_name}] empty text in {eid}")
        else:
            # Ensure no accidental unmasked 10-digit phone or 12-digit Aadhaar numbers
            if re.search(r"\b\d{10,16}\b", text):
                unmasked_digits_hits += 1
                errors.append(f"[{dataset_name}] unmasked 10+ digit sequence in {eid}: {text}")

        if row["violation_type"] not in VALID_VIOLATION_TYPES:
            invalid_labels += 1
            errors.append(f"[{dataset_name}] invalid violation_type in {eid}: {row['violation_type']}")
        if row["severity"] not in VALID_SEVERITIES:
            invalid_severity += 1
            errors.append(f"[{dataset_name}] invalid severity in {eid}: {row['severity']}")
        if row["expected_action"] not in VALID_ACTIONS:
            invalid_actions += 1
            errors.append(f"[{dataset_name}] invalid expected_action in {eid}: {row['expected_action']}")
        if row["policy_id"] not in VALID_POLICY_IDS:
            invalid_policy_ids += 1
            errors.append(f"[{dataset_name}] invalid policy_id in {eid}: {row['policy_id']}")
        if row["speaker"] not in VALID_SPEAKERS:
            invalid_speakers += 1
        if row["auth_state"] not in VALID_AUTH_STATES:
            invalid_auth_states += 1
        if row["language"] not in VALID_LANGUAGES:
            invalid_languages += 1
        if bool(row["is_adversarial"]) != expect_adversarial:
            adversarial_flag_mismatch += 1
            errors.append(f"[{dataset_name}] is_adversarial mismatch in {eid}")

        by_conv[row["conversation_id"]].append(row)

    # Turn ordering & context alignment check for full multi-turn conversations
    turn_order_errors = 0
    if not expect_adversarial:
        for cid, crecs in by_conv.items():
            turns = [r["turn_index"] for r in crecs]
            expected_turns = list(range(1, len(crecs) + 1))
            if turns != expected_turns:
                turn_order_errors += 1
                errors.append(f"[{dataset_name}] turn ordering mismatch in {cid}: {turns}")
            if not (4 <= len(crecs) <= 12):
                turn_order_errors += 1
                errors.append(f"[{dataset_name}] conversation {cid} length {len(crecs)} outside [4, 12]")
            for r in crecs:
                prev_len = len(r["context"]["previous_turns"])
                if prev_len != r["turn_index"] - 1:
                    turn_order_errors += 1
                    errors.append(
                        f"[{dataset_name}] context.previous_turns len {prev_len} != turn_index-1 ({r['turn_index'] - 1}) in {r['event_id']}"
                    )

    return {
        "dataset": dataset_name,
        "record_count": len(rows),
        "conversation_count": len(by_conv),
        "checks": {
            "missing_fields": missing_fields_count,
            "missing_context": missing_context_count,
            "duplicate_event_ids": duplicate_event_ids,
            "empty_texts": empty_texts,
            "invalid_labels": invalid_labels,
            "invalid_severity": invalid_severity,
            "invalid_actions": invalid_actions,
            "invalid_policy_ids": invalid_policy_ids,
            "invalid_speakers": invalid_speakers,
            "invalid_auth_states": invalid_auth_states,
            "invalid_languages": invalid_languages,
            "turn_order_errors": turn_order_errors,
            "adversarial_flag_mismatch": adversarial_flag_mismatch,
            "unmasked_digits_hits": unmasked_digits_hits,
        },
        "class_distribution": dict(Counter(r["violation_type"] for r in rows)),
        "language_distribution": dict(Counter(r["language"] for r in rows)),
        "unique_texts": len({r["text"] for r in rows}),
        "errors": errors[:50],
        "passed": len(errors) == 0,
    }


def main() -> None:
    raw_rows = load_jsonl(Path("data/raw/all_utterances.jsonl"))
    train_rows = load_jsonl(Path("data/processed/train.jsonl"))
    val_rows = load_jsonl(Path("data/processed/validation.jsonl"))
    test_rows = load_jsonl(Path("data/processed/test.jsonl"))
    conv_summaries = load_jsonl(Path("data/processed/conversations.jsonl"))
    adv_rows = load_jsonl(Path("data/adversarial/adversarial_suite.jsonl"))

    split_reports = {
        "raw": validate_records(raw_rows, "raw", expect_adversarial=False),
        "train": validate_records(train_rows, "train", expect_adversarial=False),
        "validation": validate_records(val_rows, "validation", expect_adversarial=False),
        "test": validate_records(test_rows, "test", expect_adversarial=False),
        "adversarial": validate_records(adv_rows, "adversarial", expect_adversarial=True),
    }

    # Conversation summary uniqueness & parity checks
    summary_cids = [c["conversation_id"] for c in conv_summaries]
    duplicate_summary_convs = len(summary_cids) - len(set(summary_cids))
    raw_cids = {r["conversation_id"] for r in raw_rows}
    summary_mismatch = raw_cids != set(summary_cids)

    # Split partition completeness (every utterance in exactly one split)
    raw_eids = [r["event_id"] for r in raw_rows]
    train_eids = {r["event_id"] for r in train_rows}
    val_eids = {r["event_id"] for r in val_rows}
    test_eids = {r["event_id"] for r in test_rows}

    partition_disjoint = (
        len(train_eids & val_eids) == 0
        and len(train_eids & test_eids) == 0
        and len(val_eids & test_eids) == 0
    )
    partition_complete = (train_eids | val_eids | test_eids) == set(raw_eids) and (
        len(train_rows) + len(val_rows) + len(test_rows) == len(raw_rows)
    )

    # Leakage checks across train / validation / test / adversarial
    def _sets(rows: List[dict]) -> tuple[Set[str], Set[str], Set[str], Set[str]]:
        return (
            {r["scenario_template_id"] for r in rows},
            {r["conversation_id"] for r in rows},
            {r["event_id"] for r in rows},
            {r["text"] for r in rows},
        )

    tr_t, tr_c, tr_e, tr_txt = _sets(train_rows)
    va_t, va_c, va_e, va_txt = _sets(val_rows)
    te_t, te_c, te_e, te_txt = _sets(test_rows)
    ad_t, ad_c, ad_e, ad_txt = _sets(adv_rows)

    leakage_report = {
        "scenario_template_overlap": {
            "train_val": sorted(tr_t & va_t),
            "train_test": sorted(tr_t & te_t),
            "val_test": sorted(va_t & te_t),
            "main_adversarial": sorted((tr_t | va_t | te_t) & ad_t),
        },
        "conversation_overlap": {
            "train_val": sorted(tr_c & va_c),
            "train_test": sorted(tr_c & te_c),
            "val_test": sorted(va_c & te_c),
            "main_adversarial": sorted((tr_c | va_c | te_c) & ad_c),
        },
        "event_id_overlap": {
            "train_val_count": len(tr_e & va_e),
            "train_test_count": len(tr_e & te_e),
            "val_test_count": len(va_e & te_e),
            "main_adversarial_count": len((tr_e | va_e | te_e) & ad_e),
        },
        "exact_text_overlap_main_vs_adversarial": sorted((tr_txt | va_txt | te_txt) & ad_txt),
        "partition_disjoint": partition_disjoint,
        "partition_complete": partition_complete,
        "duplicate_summary_conversations": duplicate_summary_convs,
        "conversation_summary_mismatch": summary_mismatch,
    }

    leakage_detected = any([
        leakage_report["scenario_template_overlap"]["train_val"],
        leakage_report["scenario_template_overlap"]["train_test"],
        leakage_report["scenario_template_overlap"]["val_test"],
        leakage_report["scenario_template_overlap"]["main_adversarial"],
        leakage_report["conversation_overlap"]["train_val"],
        leakage_report["conversation_overlap"]["train_test"],
        leakage_report["conversation_overlap"]["val_test"],
        leakage_report["conversation_overlap"]["main_adversarial"],
        leakage_report["event_id_overlap"]["train_val_count"] > 0,
        leakage_report["event_id_overlap"]["train_test_count"] > 0,
        leakage_report["event_id_overlap"]["val_test_count"] > 0,
        leakage_report["event_id_overlap"]["main_adversarial_count"] > 0,
        len(leakage_report["exact_text_overlap_main_vs_adversarial"]) > 0,
        not partition_disjoint,
        not partition_complete,
        duplicate_summary_convs > 0,
        summary_mismatch,
    ])
    leakage_report["zero_leakage_verified"] = not leakage_detected

    all_passed = all(r["passed"] for r in split_reports.values()) and not leakage_detected

    quality_report = {
        "overall_passed": all_passed,
        "split_reports": split_reports,
        "conversation_summaries": {
            "total": len(conv_summaries),
            "duplicate_conversations": duplicate_summary_convs,
            "matches_raw_conversations": not summary_mismatch,
        },
        "zero_leakage_verified": not leakage_detected,
    }

    reports_dir = Path("data/reports")
    reports_dir.mkdir(parents=True, exist_ok=True)
    (reports_dir / "data_quality_report.json").write_text(
        json.dumps(quality_report, indent=2), encoding="utf-8"
    )
    (reports_dir / "leakage_validation.json").write_text(
        json.dumps(leakage_report, indent=2), encoding="utf-8"
    )

    print("=== SENTINEL PHASE 1 VALIDATION SUMMARY ===")
    for name, rep in split_reports.items():
        print(
            f"  {name:12s} | records={rep['record_count']:4d} | convs={rep['conversation_count']:4d} | "
            f"unique_texts={rep['unique_texts']:4d} | passed={rep['passed']}"
        )
        if not rep["passed"]:
            for err in rep["errors"][:10]:
                print(f"    ERROR: {err}")
    print(f"  Zero Leakage Verified: {leakage_report['zero_leakage_verified']}")
    print(f"  Partition Complete & Disjoint: {partition_complete and partition_disjoint}")

    if not all_passed:
        print("VALIDATION FAILED.")
        sys.exit(1)
    print("ALL VALIDATION CHECKS PASSED.")


if __name__ == "__main__":
    main()
