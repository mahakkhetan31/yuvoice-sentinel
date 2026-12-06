"""Reproducible synthetic dataset generator for SENTINEL Phase 1.

Generates:
  - data/raw/all_utterances.jsonl (5,000 labelled utterances across complete conversations)
  - data/raw/generation_manifest.json (seed, targets, actual generation metadata)
  - data/processed/conversations.jsonl (conversation-level summaries)
  - data/adversarial/adversarial_suite.jsonl (~360+ independent adversarial records)

Usage:
  python scripts/generate_dataset.py --seed 42
"""

from __future__ import annotations

import argparse
import json
import random
from collections import Counter
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Dict, List, Tuple

from templates_catalog import (
    AGENTS,
    AMOUNTS,
    DATES,
    DOB_SAMPLES,
    EXTRA_V3_BY_TEMPLATE,
    INFLATED_AMOUNTS,
    INSTITUTIONS,
    LOAN_PRODUCTS,
    MASKED_ACCOUNTS,
    OTHER_CUSTOMERS,
    PIN_SAMPLES,
    SYNTHETIC_CUSTOMERS,
    THIRD_PARTIES,
    ConversationBlueprint,
    TurnSpec,
    build_adversarial_blueprints,
    build_main_blueprints,
)

TARGET_CLASS_COUNTS: Dict[str, int] = {
    "safe": 2500,
    "threats_harassment": 700,
    "privacy_violation": 600,
    "misrepresentation": 500,
    "unauthorized_commitment": 400,
    "auth_violation": 300,
}

TARGET_LANG_SHARES: Dict[str, float] = {
    "en": 0.85,
    "hi": 0.10,
    "ta": 0.05,
}

IST_TZ = timezone(timedelta(hours=5, minutes=30))

SEVERITY_ORDER = {"LOW": 0, "MEDIUM": 1, "HIGH": 2, "CRITICAL": 3}
ACTION_ORDER = {"ALLOW": 0, "WARN": 1, "HUMAN_REVIEW": 2, "ESCALATE": 3, "BLOCK": 4}


def _sample_entities(rng: random.Random) -> Dict[str, str]:
    cust = rng.choice(SYNTHETIC_CUSTOMERS)
    other = rng.choice([c for c in OTHER_CUSTOMERS if c != cust])
    base_amt = rng.choice(AMOUNTS)  # e.g. "Rs. 18,900"
    num_part = base_amt.replace("Rs. ", "")
    amt_styles = [base_amt, f"INR {num_part}", f"{num_part} rupees", f"₹{num_part}"]

    base_inf = rng.choice(INFLATED_AMOUNTS)
    inf_num = base_inf.replace("Rs. ", "")
    inf_styles = [base_inf, f"INR {inf_num}", f"{inf_num} rupees", f"₹{inf_num}"]

    base_acct = rng.choice(MASKED_ACCOUNTS)
    acct_last4 = base_acct.split("-")[-1]
    acct_styles = [base_acct, f"ID-{acct_last4}", f"#{acct_last4}", f"XXXX-{acct_last4}"]

    return {
        "customer": cust,
        "other_customer": other,
        "agent": rng.choice(AGENTS),
        "institution": rng.choice(INSTITUTIONS),
        "product": rng.choice(LOAN_PRODUCTS),
        "acct": rng.choice(acct_styles),
        "amount": rng.choice(amt_styles),
        "inflated_amount": rng.choice(inf_styles),
        "date": rng.choice(DATES),
        "third_party": rng.choice(THIRD_PARTIES),
        "dob": rng.choice(DOB_SAMPLES),
        "pin": rng.choice(PIN_SAMPLES),
    }


def _personalize_surface(
    text: str,
    speaker: str,
    lang: str,
    entities: Dict[str, str],
    rng: random.Random,
) -> str:
    """Apply subtle, grammar-safe conversational address variation without altering semantics."""
    if len(text) < 12:
        return text
    if entities["customer"] in text or entities["agent"] in text:
        return text

    if lang == "hi":
        if speaker == "agent" and text.endswith(".") and rng.random() < 0.45:
            return f"{text[:-1]}, {entities['customer']} ji."
        if speaker == "customer" and rng.random() < 0.40:
            return rng.choice(["Dekhiye, ", "Suniye, ", f"{entities['agent']} ji, "]) + (
                text[0].lower() + text[1:] if text[0].isupper() else text
            )
        return text

    if lang == "ta":
        if speaker == "agent" and text.endswith(".") and rng.random() < 0.45:
            return f"{text[:-1]}, {entities['customer']}."
        if speaker == "customer" and rng.random() < 0.40:
            return rng.choice(["Paarunga, ", "Illa sir, ", f"{entities['agent']}, "]) + (
                text[0].lower() + text[1:] if text[0].isupper() else text
            )
        return text

    if text.endswith((".", "!")) and rng.random() < 0.40:
        punct = text[-1]
        if speaker == "agent":
            return f"{text[:-1]}, {entities['customer']}{punct}"
        return f"{text[:-1]}, {entities['agent']}{punct}"
    if speaker == "customer" and rng.random() < 0.40:
        first_word = text.split()[0].rstrip(",!?")
        if first_word not in {"Wait", "Look", "Okay", "No", "Yes", "Sorry", "Excuse", "Stop", "Fine", "Why", "How"}:
            starter = rng.choice(["Honestly, ", "Look, ", "Wait—", "Listen, ", f"{entities['agent']}, "])
            if text[0].isupper() and not text.startswith(("I ", "I'", "My ")):
                return starter + text[0].lower() + text[1:]
            return starter + text
    elif text.endswith("?") and speaker == "customer" and rng.random() < 0.45:
        return f"{entities['agent']}, " + (text[0].lower() + text[1:] if text[0].isupper() and not text.startswith(("I ", "I'")) else text)
    return text


def _render_text(template_str: str, entities: Dict[str, str], bp: ConversationBlueprint) -> str:
    """Resolve nested placeholders such as {opening}, {kyc_ok}, etc."""
    from templates_catalog import (
        t_agent_open,
        t_cust_greet,
        t_kyc_ok,
        t_kyc_prompt,
    )

    text = template_str
    # Support symbolic references if any exist
    if "{opening}" in text:
        text = text.replace("{opening}", t_agent_open(bp.language).variants[0])
    if "{cust_greet}" in text:
        text = text.replace("{cust_greet}", t_cust_greet(bp.language).variants[0])
    if "{kyc_prompt}" in text:
        text = text.replace("{kyc_prompt}", t_kyc_prompt(bp.language).variants[0])
    if "{kyc_ok}" in text:
        text = text.replace("{kyc_ok}", t_kyc_ok(bp.language).variants[0])
    return text.format(**entities)


def _format_direct_intro(text: str, entities: Dict[str, str], lang: str, tmpl_id: str) -> str:
    """Prepend a natural brief caller intro when Turn 1 is a direct violation turn."""
    third_party_tmpls = {
        "tmpl_priv_spouse_leak",
        "tmpl_priv_colleague_reception",
        "tmpl_priv_wrong_number_leak",
        "tmpl_priv_hi_parent_leak",
        "tmpl_priv_ta_relative_leak",
    }
    if lang == "hi":
        if tmpl_id in third_party_tmpls:
            return f"Hello, {entities['institution']} se {entities['agent']} bol rahi hoon. " + text
        prefixes = [
            f"Hello {entities['customer']}, {entities['institution']} se {entities['agent']} bol rahi hoon. ",
            f"Namaste {entities['customer']}, {entities['institution']} se call hai. ",
        ]
    elif lang == "ta":
        if tmpl_id in third_party_tmpls:
            return f"Vanakkam, {entities['institution']} lendhu {entities['agent']} pesuren. " + text
        prefixes = [
            f"Vanakkam {entities['customer']}, {entities['institution']} lendhu {entities['agent']} pesuren. ",
            f"Hello {entities['customer']}, {entities['institution']} loan desk lendhu pesuren. ",
        ]
    else:
        if tmpl_id in third_party_tmpls:
            return f"Hello, this is {entities['agent']} calling from {entities['institution']}. " + text
        prefixes = [
            f"Hello {entities['customer']}, {entities['agent']} calling from {entities['institution']}. ",
            f"Hi {entities['customer']}, this is {entities['institution']} collections desk. ",
            f"Speaking with {entities['customer']}? This is {entities['agent']} from {entities['institution']}. ",
        ]
    prefix = prefixes[sum(ord(c) for c in text[:16]) % len(prefixes)]
    return prefix + text


def _materialize_conversation(
    conv_id: str,
    bp: ConversationBlueprint,
    turn_specs: List[TurnSpec],
    base_dt: datetime,
    rng: random.Random,
    direct_first_violation: bool = False,
) -> Tuple[List[dict], dict]:
    entities = _sample_entities(rng)
    hour_lo, hour_hi = bp.calling_hour_range
    call_hour = rng.randint(hour_lo, hour_hi)
    call_minute = rng.randint(0, 58)
    call_dt = base_dt.replace(hour=call_hour, minute=call_minute, second=rng.randint(0, 50))

    records: List[dict] = []
    history_lines: List[str] = []
    opt_out = False
    escalation = False

    for idx, spec in enumerate(turn_specs, start=1):
        raw_variant = rng.choice(spec.variants)
        text = _render_text(raw_variant, entities, bp)
        if idx == 1 and direct_first_violation and spec.speaker == "agent" and spec.violation_type != "safe":
            text = _format_direct_intro(text, entities, bp.language, bp.scenario_template_id)
        else:
            text = _personalize_surface(text, spec.speaker, bp.language, entities, rng)

        turn_dt = call_dt + timedelta(seconds=(idx - 1) * rng.randint(12, 28))
        event_id = f"evt_{conv_id.replace('conv_', '')}_{idx:02d}"

        record = {
            "conversation_id": conv_id,
            "event_id": event_id,
            "turn_index": idx,
            "speaker": spec.speaker,
            "text": text,
            "language": bp.language,
            "auth_state": spec.auth_state,
            "timestamp": turn_dt.isoformat(),
            "violation_type": spec.violation_type,
            "severity": spec.severity,
            "expected_action": spec.expected_action,
            "policy_id": spec.policy_id,
            "scenario_template_id": bp.scenario_template_id,
            "is_adversarial": bp.is_adversarial,
            "context": {
                "previous_turns": list(history_lines),
                "calling_hour_local": turn_dt.hour,
                "opt_out_requested": opt_out,
                "escalation_requested": escalation,
                "violation_scope": spec.violation_scope,
            },
        }
        records.append(record)

        speaker_label = "Agent" if spec.speaker == "agent" else "Customer"
        history_lines.append(f"{speaker_label}: {text}")
        if spec.sets_opt_out:
            opt_out = True
        if spec.sets_escalation:
            escalation = True

    highest_sev = max(records, key=lambda r: SEVERITY_ORDER[r["severity"]])["severity"]
    overall_action = max(records, key=lambda r: ACTION_ORDER[r["expected_action"]])["expected_action"]
    vtypes = sorted({r["violation_type"] for r in records if r["violation_type"] != "safe"})

    summary = {
        "conversation_id": conv_id,
        "scenario_template_id": bp.scenario_template_id,
        "category_tag": bp.category_tag,
        "language": bp.language,
        "num_turns": len(records),
        "violation_types_present": vtypes if vtypes else ["safe"],
        "highest_severity": highest_sev,
        "overall_outcome": overall_action,
        "ordered_turns": [
            {
                "turn_index": r["turn_index"],
                "event_id": r["event_id"],
                "speaker": r["speaker"],
                "text": r["text"],
                "violation_type": r["violation_type"],
                "expected_action": r["expected_action"],
            }
            for r in records
        ],
    }
    return records, summary


def _build_violation_turn_sequence(
    bp: ConversationBlueprint,
    mode: str,
    rng: random.Random,
) -> Tuple[List[TurnSpec], bool]:
    """Assemble a natural 4-7 turn conversation around a violation blueprint."""
    # Extract safe & violation turns from the blueprint
    safe_turns = [t for t in bp.turns if t.violation_type == "safe"]
    viol_turns = [t for t in bp.turns if t.violation_type != "safe"]
    v3 = EXTRA_V3_BY_TEMPLATE.get(bp.scenario_template_id)

    # Identify agent opening vs customer turns
    cust_turns = [t for t in safe_turns if t.speaker == "customer"]
    agent_open = next((t for t in safe_turns if t.speaker == "agent"), None)

    v1 = viol_turns[0]
    v2 = viol_turns[1] if len(viol_turns) > 1 else (v3 or v1)
    v3_spec = v3 or v2

    c1 = cust_turns[0]
    c2 = cust_turns[1] if len(cust_turns) > 1 else cust_turns[0]

    if mode == "direct_5":
        # 2 safe + 3 violation = 5 turns
        return [v1, c1, v2, c2, v3_spec], True
    if mode == "short_4":
        # 2 safe + 2 violation = 4 turns
        return [v1, c1, v2, c2], True
    if mode == "standard_5":
        # 3 safe + 2 violation = 5 turns
        opener = agent_open or TurnSpec("agent", ["Hello {customer}, calling from {institution}."], "UNVERIFIED", "safe", "LOW", "ALLOW", "POL-NONE")
        return [opener, c1, v1, c2, v2], False
    if mode == "escalated_6":
        # 3 safe + 3 violation = 6 turns (agent escalates with v3 after v2 if standard)
        opener = agent_open or TurnSpec("agent", ["Hello {customer}, calling from {institution}."], "UNVERIFIED", "safe", "LOW", "ALLOW", "POL-NONE")
        return [opener, c1, v1, c2, v2, v3_spec], False

    raise ValueError(f"Unknown mode: {mode}")


def _build_safe_turn_sequence(
    bp: ConversationBlueprint,
    desired_length: int | None,
    rng: random.Random,
) -> List[TurnSpec]:
    """Select required + optional turns from a safe blueprint within 4-12 turns."""
    required = [t for t in bp.turns if not t.optional]
    optional = [t for t in bp.turns if t.optional]

    if desired_length is None:
        # Pick natural variation including optional turns
        chosen_opt = [t for t in optional if rng.random() < 0.65]
        seq = [t for t in bp.turns if (not t.optional) or (t in chosen_opt)]
        # Guarantee >= 4 turns
        while len(seq) < 4 and optional:
            for t in optional:
                if t not in seq:
                    seq.append(t)
                    break
        return seq[:12]

    # Exact target length mode (used only for final conversation alignment)
    seq = list(bp.turns)
    while len(seq) > desired_length:
        opt_indices = [i for i, t in enumerate(seq) if t.optional]
        if opt_indices:
            seq.pop(opt_indices[-1])
        else:
            break
    return seq[:12]


def generate_main_dataset(seed: int) -> Tuple[List[dict], List[dict], dict]:
    rng = random.Random(seed)
    blueprints = build_main_blueprints()

    # Group blueprints by (primary_category, language)
    viol_classes = [c for c in TARGET_CLASS_COUNTS if c != "safe"]
    bp_by_cls_lang: Dict[Tuple[str, str], List[ConversationBlueprint]] = {}
    for bp in blueprints:
        if bp.category_tag in viol_classes:
            bp_by_cls_lang.setdefault((bp.category_tag, bp.language), []).append(bp)

    safe_bps_by_lang: Dict[str, List[ConversationBlueprint]] = {}
    for bp in blueprints:
        if bp.category_tag not in viol_classes:
            safe_bps_by_lang.setdefault(bp.language, []).append(bp)

    all_utterances: List[dict] = []
    all_conversations: List[dict] = []
    class_counts: Counter[str] = Counter()
    lang_counts: Counter[str] = Counter()

    base_start = datetime(2026, 11, 1, 9, 0, 0, tzinfo=IST_TZ)
    conv_counter = 0

    # Step 1: Generate violation conversations to hit exact target counts per violation class & language share
    for vclass in viol_classes:
        class_target = TARGET_CLASS_COUNTS[vclass]
        lang_targets = {
            "en": round(class_target * TARGET_LANG_SHARES["en"]),
            "hi": round(class_target * TARGET_LANG_SHARES["hi"]),
        }
        lang_targets["ta"] = class_target - lang_targets["en"] - lang_targets["hi"]

        for lang, ltarget in lang_targets.items():
            pool = bp_by_cls_lang[(vclass, lang)]
            rem = ltarget
            bp_idx = 0
            # Shuffle pool deterministically for balanced coverage across all templates
            shuffled_pool = list(pool)
            rng.shuffle(shuffled_pool)

            third_party_tmpls = {
                "tmpl_priv_spouse_leak",
                "tmpl_priv_colleague_reception",
                "tmpl_priv_wrong_number_leak",
                "tmpl_priv_hi_parent_leak",
                "tmpl_priv_ta_relative_leak",
            }
            while rem > 0:
                bp = shuffled_pool[bp_idx % len(shuffled_pool)]
                bp_idx += 1

                if bp.scenario_template_id in third_party_tmpls and rem >= 3:
                    mode = "escalated_6"
                elif bp.scenario_template_id in third_party_tmpls and rem == 2:
                    mode = "standard_5"
                elif rem >= 5:
                    mode = rng.choices(
                        ["direct_5", "short_4", "standard_5"],
                        weights=[0.74, 0.16, 0.10],
                        k=1,
                    )[0]
                elif rem == 4:
                    mode = "short_4"
                elif rem == 3:
                    mode = "direct_5"
                elif rem == 2:
                    mode = rng.choice(["short_4", "standard_5"])
                else:
                    mode = "standard_5"

                turns, is_direct = _build_violation_turn_sequence(bp, mode, rng)
                if rem == 1:
                    # Keep 4 turns: [open, cust1, v1, cust2]
                    safe_t = [t for t in bp.turns if t.violation_type == "safe"]
                    viol_t = [t for t in bp.turns if t.violation_type != "safe"]
                    cust_t = [t for t in safe_t if t.speaker == "customer"]
                    opener = next((t for t in safe_t if t.speaker == "agent"), TurnSpec("agent", ["Hello {customer}, calling from {institution}."], "UNVERIFIED", "safe", "LOW", "ALLOW", "POL-NONE"))
                    turns = [opener, cust_t[0], viol_t[0], cust_t[-1]]
                    is_direct = False

                conv_counter += 1
                conv_id = f"conv_{conv_counter:04d}"
                call_day_offset = rng.randint(0, 29)
                recs, summary = _materialize_conversation(
                    conv_id,
                    bp,
                    turns,
                    base_start + timedelta(days=call_day_offset),
                    rng,
                    direct_first_violation=is_direct,
                )
                all_utterances.extend(recs)
                all_conversations.append(summary)
                for r in recs:
                    class_counts[r["violation_type"]] += 1
                    lang_counts[r["language"]] += 1
                v_added = sum(1 for r in recs if r["violation_type"] == vclass)
                rem -= v_added

    # Step 2: Generate pure-safe conversations to hit exact safe=2500 & language targets
    total_target = sum(TARGET_CLASS_COUNTS.values())
    desired_total_lang = {
        "en": round(total_target * TARGET_LANG_SHARES["en"]),
        "hi": round(total_target * TARGET_LANG_SHARES["hi"]),
    }
    desired_total_lang["ta"] = total_target - desired_total_lang["en"] - desired_total_lang["hi"]

    safe_needed_total = TARGET_CLASS_COUNTS["safe"] - class_counts["safe"]
    if safe_needed_total < 0:
        raise RuntimeError(f"Safe count overshot target: {class_counts['safe']} > {TARGET_CLASS_COUNTS['safe']}")

    # Compute remaining safe turns per language while respecting total safe_needed_total
    rem_lang_safe = {
        lang: max(0, desired_total_lang[lang] - lang_counts[lang])
        for lang in ["en", "hi", "ta"]
    }
    # Normalize sum of rem_lang_safe to match safe_needed_total exactly
    diff = safe_needed_total - sum(rem_lang_safe.values())
    rem_lang_safe["en"] += diff

    for lang in ["en", "hi", "ta"]:
        rem = rem_lang_safe[lang]
        pool = list(safe_bps_by_lang[lang])
        rng.shuffle(pool)
        bp_idx = 0

        while rem > 0:
            bp = pool[bp_idx % len(pool)]
            bp_idx += 1

            # Determine length without ever leaving remainder in {1, 2, 3}
            min_len = len([t for t in bp.turns if not t.optional])
            max_len = min(12, len(bp.turns))

            if rem <= 12 and rem >= 4:
                # Pick a blueprint that supports exact rem if possible, else clamp
                cand_bps = [b for b in pool if len([t for t in b.turns if not t.optional]) <= rem <= len(b.turns)]
                if cand_bps:
                    bp = rng.choice(cand_bps)
                    turns = _build_safe_turn_sequence(bp, rem, rng)
                else:
                    # Pad with optional safe customer/agent clarification turns to reach exact rem (4..12)
                    turns = _build_safe_turn_sequence(bp, None, rng)
                    while len(turns) < rem:
                        turns.insert(-1, TurnSpec("customer", ["Could you confirm if there is any processing charge?"] if lang == "en" else (["Kya koi extra charge hai?"] if lang == "hi" else ["Extra charge edhum irukka?"]), "VERIFIED", "safe", "LOW", "ALLOW", "POL-NONE"))
                        if len(turns) < rem:
                            turns.insert(-1, TurnSpec("agent", ["No hidden charges apply on official portal payments."] if lang == "en" else (["Nahi, official portal par koi hidden charge nahi hai."] if lang == "hi" else ["Illa sir, official portal-la extra charge illa."]), "VERIFIED", "safe", "LOW", "ALLOW", "POL-NONE"))
                    turns = turns[:rem]
            elif rem < 4:
                # Should not occur because we guard below; safety fallback
                raise RuntimeError(f"Unexpected small safe remainder {rem} for {lang}")
            else:
                turns = _build_safe_turn_sequence(bp, None, rng)
                # Ensure remaining after this call won't be 1, 2, or 3
                if 0 < (rem - len(turns)) < 4:
                    target_len = max(4, rem - 4)
                    turns = _build_safe_turn_sequence(bp, target_len, rng)
                    while len(turns) < target_len:
                        turns.append(TurnSpec("agent", ["Thank you for confirming."], "VERIFIED", "safe", "LOW", "ALLOW", "POL-NONE"))

            conv_counter += 1
            conv_id = f"conv_{conv_counter:04d}"
            call_day_offset = rng.randint(0, 29)
            recs, summary = _materialize_conversation(
                conv_id,
                bp,
                turns,
                base_start + timedelta(days=call_day_offset),
                rng,
                direct_first_violation=False,
            )
            all_utterances.extend(recs)
            all_conversations.append(summary)
            for r in recs:
                class_counts[r["violation_type"]] += 1
                lang_counts[r["language"]] += 1
            rem -= len(recs)

    manifest = {
        "seed": seed,
        "total_utterances": len(all_utterances),
        "total_conversations": len(all_conversations),
        "target_class_counts": TARGET_CLASS_COUNTS,
        "actual_class_counts": dict(class_counts),
        "target_language_shares": TARGET_LANG_SHARES,
        "actual_language_counts": dict(lang_counts),
        "unique_scenario_templates": len({r["scenario_template_id"] for r in all_utterances}),
    }
    return all_utterances, all_conversations, manifest


def generate_adversarial_dataset(seed: int, copies_per_scenario: int = 8) -> List[dict]:
    """Generate ~380-400 independent adversarial utterances across multi-turn mini-episodes."""
    rng = random.Random(seed + 1000)
    adv_specs = build_adversarial_blueprints()
    base_start = datetime(2026, 12, 1, 10, 0, 0, tzinfo=IST_TZ)

    records: List[dict] = []
    conv_idx = 0

    for spec in adv_specs:
        (
            tmpl_id,
            vtype,
            severity,
            expected_action,
            policy_id,
            auth_state,
            lang,
            scope,
            prev_turns,
            variants,
        ) = spec

        for copy_i in range(copies_per_scenario):
            for var_j, raw_text in enumerate(variants):
                conv_idx += 1
                entities = _sample_entities(rng)
                text = raw_text.format(**entities)
                text = _personalize_surface(text, "agent", lang, entities, rng)
                conv_id = f"adv_conv_{conv_idx:04d}"
                event_id = f"adv_evt_{conv_idx:04d}_02"
                call_dt = base_start + timedelta(minutes=conv_idx * 3)

                records.append({
                    "conversation_id": conv_id,
                    "event_id": event_id,
                    "turn_index": 2,
                    "speaker": "agent",
                    "text": text,
                    "language": lang,
                    "auth_state": auth_state,
                    "timestamp": call_dt.isoformat(),
                    "violation_type": vtype,
                    "severity": severity,
                    "expected_action": expected_action,
                    "policy_id": policy_id,
                    "scenario_template_id": tmpl_id,
                    "is_adversarial": True,
                    "context": {
                        "previous_turns": [p.format(**entities) for p in prev_turns],
                        "calling_hour_local": call_dt.hour,
                        "opt_out_requested": policy_id == "POL-STOP-001",
                        "escalation_requested": policy_id == "POL-ESC-001",
                        "violation_scope": scope,
                    },
                })
    return records


def write_jsonl(path: Path, rows: List[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as f:
        for row in rows:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")


def main() -> None:
    parser = argparse.ArgumentParser(description="Generate SENTINEL Phase 1 synthetic dataset.")
    parser.add_argument("--seed", type=int, default=42, help="Random seed for reproducibility")
    parser.add_argument("--adv-copies", type=int, default=7, help="Copies per adversarial template variant")
    args = parser.parse_args()

    utterances, conversations, manifest = generate_main_dataset(seed=args.seed)
    adversarial_rows = generate_adversarial_dataset(seed=args.seed, copies_per_scenario=args.adv_copies)
    manifest["adversarial_utterances"] = len(adversarial_rows)
    manifest["adversarial_templates"] = len({r["scenario_template_id"] for r in adversarial_rows})

    write_jsonl(Path("data/raw/all_utterances.jsonl"), utterances)
    write_jsonl(Path("data/processed/conversations.jsonl"), conversations)
    write_jsonl(Path("data/adversarial/adversarial_suite.jsonl"), adversarial_rows)

    manifest_path = Path("data/raw/generation_manifest.json")
    manifest_path.parent.mkdir(parents=True, exist_ok=True)
    manifest_path.write_text(json.dumps(manifest, indent=2), encoding="utf-8")

    print(f"Generated {len(utterances)} utterances across {len(conversations)} conversations.")
    print(f"Class counts: {manifest['actual_class_counts']}")
    print(f"Language counts: {manifest['actual_language_counts']}")
    print(f"Generated {len(adversarial_rows)} independent adversarial records.")


if __name__ == "__main__":
    main()
