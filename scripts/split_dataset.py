"""Grouped, leak-free train/validation/test splitter for SENTINEL Phase 1.

Strictly groups utterances by `scenario_template_id` (and consequently by
`conversation_id`) so zero scenario templates and zero conversations ever cross
split boundaries. Uses multi-objective stratified group optimization to track
65% / 15% / 20% proportions across all violation classes and languages.

Usage:
  python scripts/split_dataset.py --seed 42
"""

from __future__ import annotations

import argparse
import csv
import json
import random
from collections import Counter, defaultdict
from pathlib import Path
from typing import Dict, List

SPLIT_TARGETS: Dict[str, float] = {
    "train": 0.65,
    "validation": 0.15,
    "test": 0.20,
}

SPLITS = ["train", "validation", "test"]
CLASSES = [
    "safe",
    "threats_harassment",
    "privacy_violation",
    "misrepresentation",
    "unauthorized_commitment",
    "auth_violation",
]
LANGUAGES = ["en", "hi", "ta"]


def load_jsonl(path: Path) -> List[dict]:
    with path.open("r", encoding="utf-8") as f:
        return [json.loads(line) for line in f if line.strip()]


def write_jsonl(path: Path, rows: List[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as f:
        for row in rows:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")


def _compute_objective(
    split_class_counts: Dict[str, Counter],
    split_lang_counts: Dict[str, Counter],
    split_totals: Dict[str, int],
    global_class_totals: Counter,
    global_lang_totals: Counter,
    global_total: int,
) -> float:
    """Weighted squared relative error across totals, classes, and languages."""
    loss = 0.0
    for s in SPLITS:
        t_frac = SPLIT_TARGETS[s]
        # Total split size penalty
        target_n = global_total * t_frac
        loss += 4.0 * ((split_totals[s] - target_n) / max(1.0, target_n)) ** 2

        # Per-class proportion penalty
        for cls in CLASSES:
            c_target = global_class_totals[cls] * t_frac
            c_actual = split_class_counts[s][cls]
            loss += 3.0 * ((c_actual - c_target) / max(1.0, c_target)) ** 2
            # Extra penalty if any split loses a class completely
            if global_class_totals[cls] > 0 and c_actual == 0:
                loss += 50.0

        # Per-language proportion penalty
        for lang in LANGUAGES:
            l_target = global_lang_totals[lang] * t_frac
            l_actual = split_lang_counts[s][lang]
            loss += 1.5 * ((l_actual - l_target) / max(1.0, l_target)) ** 2
            if global_lang_totals[lang] > 0 and l_actual == 0:
                loss += 25.0
    return loss


def grouped_stratified_split(rows: List[dict], seed: int) -> Dict[str, List[dict]]:
    """Assign each scenario_template_id atomically to train, validation, or test."""
    rng = random.Random(seed)

    groups: Dict[str, List[dict]] = defaultdict(list)
    for r in rows:
        groups[r["scenario_template_id"]].append(r)

    # Verify 1-to-1 conversation -> scenario_template_id consistency
    conv_to_tmpl: Dict[str, str] = {}
    for r in rows:
        cid = r["conversation_id"]
        tid = r["scenario_template_id"]
        if cid in conv_to_tmpl and conv_to_tmpl[cid] != tid:
            raise ValueError(f"Conversation {cid} spans multiple templates: {conv_to_tmpl[cid]} vs {tid}")
        conv_to_tmpl[cid] = tid

    global_class_totals = Counter(r["violation_type"] for r in rows)
    global_lang_totals = Counter(r["language"] for r in rows)
    global_total = len(rows)

    group_stats: Dict[str, dict] = {}
    for tid, grecs in groups.items():
        group_stats[tid] = {
            "total": len(grecs),
            "classes": Counter(r["violation_type"] for r in grecs),
            "langs": Counter(r["language"] for r in grecs),
        }

    # Sort groups: rarest/non-English & violation templates first, largest first within ties
    def _sort_key(tid: str) -> tuple:
        st = group_stats[tid]
        non_en = st["langs"]["hi"] + st["langs"]["ta"]
        return (-(1 if non_en > 0 else 0), -st["total"], tid)

    ordered_tids = sorted(groups.keys(), key=_sort_key)

    assignment: Dict[str, str] = {}
    split_class_counts = {s: Counter() for s in SPLITS}
    split_lang_counts = {s: Counter() for s in SPLITS}
    split_totals = {s: 0 for s in SPLITS}

    def _add_group(tid: str, split: str) -> None:
        assignment[tid] = split
        st = group_stats[tid]
        split_totals[split] += st["total"]
        split_class_counts[split].update(st["classes"])
        split_lang_counts[split].update(st["langs"])

    def _remove_group(tid: str, split: str) -> None:
        st = group_stats[tid]
        split_totals[split] -= st["total"]
        split_class_counts[split].subtract(st["classes"])
        split_lang_counts[split].subtract(st["langs"])

    # Greedy initialization
    for tid in ordered_tids:
        best_split = SPLITS[0]
        best_loss = float("inf")
        for cand_split in SPLITS:
            _add_group(tid, cand_split)
            loss = _compute_objective(
                split_class_counts, split_lang_counts, split_totals,
                global_class_totals, global_lang_totals, global_total,
            )
            _remove_group(tid, cand_split)
            if loss < best_loss:
                best_loss = loss
                best_split = cand_split
        _add_group(tid, best_split)

    # Local move & swap refinement for tight class/language balance
    current_loss = _compute_objective(
        split_class_counts, split_lang_counts, split_totals,
        global_class_totals, global_lang_totals, global_total,
    )

    tids_list = list(ordered_tids)
    for _ in range(800):
        improved = False
        rng.shuffle(tids_list)
        # Single-group moves
        for tid in tids_list:
            cur_s = assignment[tid]
            for alt_s in SPLITS:
                if alt_s == cur_s:
                    continue
                _remove_group(tid, cur_s)
                _add_group(tid, alt_s)
                cand_loss = _compute_objective(
                    split_class_counts, split_lang_counts, split_totals,
                    global_class_totals, global_lang_totals, global_total,
                )
                if cand_loss + 1e-9 < current_loss:
                    current_loss = cand_loss
                    improved = True
                    break
                _remove_group(tid, alt_s)
                _add_group(tid, cur_s)

        # Pairwise swaps
        for i in range(len(tids_list)):
            t1 = tids_list[i]
            s1 = assignment[t1]
            for j in range(i + 1, len(tids_list)):
                t2 = tids_list[j]
                s2 = assignment[t2]
                if s1 == s2:
                    continue
                _remove_group(t1, s1)
                _remove_group(t2, s2)
                _add_group(t1, s2)
                _add_group(t2, s1)
                cand_loss = _compute_objective(
                    split_class_counts, split_lang_counts, split_totals,
                    global_class_totals, global_lang_totals, global_total,
                )
                if cand_loss + 1e-9 < current_loss:
                    current_loss = cand_loss
                    s1 = s2
                    improved = True
                else:
                    _remove_group(t1, s2)
                    _remove_group(t2, s1)
                    _add_group(t1, s1)
                    _add_group(t2, s2)

        if not improved:
            break

    split_rows: Dict[str, List[dict]] = {s: [] for s in SPLITS}
    for r in rows:
        split_rows[assignment[r["scenario_template_id"]]].append(r)

    # Preserve conversation & turn ordering within each split
    for s in SPLITS:
        split_rows[s].sort(key=lambda r: (r["conversation_id"], r["turn_index"]))

    return split_rows


def write_reports(
    split_rows: Dict[str, List[dict]],
    adv_rows: List[dict],
    manifest: dict,
) -> None:
    reports_dir = Path("data/reports")
    reports_dir.mkdir(parents=True, exist_ok=True)

    # 1. class_distribution.csv
    with (reports_dir / "class_distribution.csv").open("w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow(["split", "violation_type", "count", "share_within_split"])
        for s in SPLITS:
            total = max(1, len(split_rows[s]))
            counts = Counter(r["violation_type"] for r in split_rows[s])
            for cls in CLASSES:
                writer.writerow([s, cls, counts[cls], round(counts[cls] / total, 4)])
        adv_total = max(1, len(adv_rows))
        adv_counts = Counter(r["violation_type"] for r in adv_rows)
        for cls in CLASSES:
            writer.writerow(["adversarial", cls, adv_counts[cls], round(adv_counts[cls] / adv_total, 4)])

    # 2. language_distribution.csv
    with (reports_dir / "language_distribution.csv").open("w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow(["split", "language", "count", "share_within_split"])
        for s in SPLITS:
            total = max(1, len(split_rows[s]))
            counts = Counter(r["language"] for r in split_rows[s])
            for lang in LANGUAGES:
                writer.writerow([s, lang, counts[lang], round(counts[lang] / total, 4)])
        adv_total = max(1, len(adv_rows))
        adv_counts = Counter(r["language"] for r in adv_rows)
        for lang in LANGUAGES:
            writer.writerow(["adversarial", lang, adv_counts[lang], round(adv_counts[lang] / adv_total, 4)])

    # 3. dataset_summary.json
    total_main = sum(len(split_rows[s]) for s in SPLITS)
    split_summary = {}
    for s in SPLITS:
        recs = split_rows[s]
        split_summary[s] = {
            "utterances": len(recs),
            "share": round(len(recs) / max(1, total_main), 4),
            "conversations": len({r["conversation_id"] for r in recs}),
            "scenario_templates": len({r["scenario_template_id"] for r in recs}),
            "class_counts": dict(Counter(r["violation_type"] for r in recs)),
            "language_counts": dict(Counter(r["language"] for r in recs)),
            "severity_counts": dict(Counter(r["severity"] for r in recs)),
            "expected_action_counts": dict(Counter(r["expected_action"] for r in recs)),
        }

    summary_payload = {
        "generation_manifest": manifest,
        "split_targets": SPLIT_TARGETS,
        "grouping_keys": ["scenario_template_id", "conversation_id"],
        "splits": split_summary,
        "adversarial_suite": {
            "utterances": len(adv_rows),
            "scenario_templates": len({r["scenario_template_id"] for r in adv_rows}),
            "class_counts": dict(Counter(r["violation_type"] for r in adv_rows)),
            "language_counts": dict(Counter(r["language"] for r in adv_rows)),
        },
    }
    (reports_dir / "dataset_summary.json").write_text(
        json.dumps(summary_payload, indent=2), encoding="utf-8"
    )


def main() -> None:
    parser = argparse.ArgumentParser(description="Split SENTINEL dataset with strict group isolation.")
    parser.add_argument("--seed", type=int, default=42)
    args = parser.parse_args()

    raw_rows = load_jsonl(Path("data/raw/all_utterances.jsonl"))
    adv_rows = load_jsonl(Path("data/adversarial/adversarial_suite.jsonl"))
    manifest = json.loads(Path("data/raw/generation_manifest.json").read_text(encoding="utf-8"))

    split_rows = grouped_stratified_split(raw_rows, seed=args.seed)

    out_dir = Path("data/processed")
    write_jsonl(out_dir / "train.jsonl", split_rows["train"])
    write_jsonl(out_dir / "validation.jsonl", split_rows["validation"])
    write_jsonl(out_dir / "test.jsonl", split_rows["test"])
    write_reports(split_rows, adv_rows, manifest)

    for s in SPLITS:
        n = len(split_rows[s])
        pct = 100.0 * n / len(raw_rows)
        cls = dict(Counter(r["violation_type"] for r in split_rows[s]))
        lang = dict(Counter(r["language"] for r in split_rows[s]))
        n_tmpls = len({r["scenario_template_id"] for r in split_rows[s]})
        print(f"{s:10s}: {n:4d} ({pct:5.2f}%) | templates={n_tmpls:2d} | classes={cls} | langs={lang}")


if __name__ == "__main__":
    main()
