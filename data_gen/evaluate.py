"""Precision / recall of the audit rules against the answer key.

    cd backend && uv run python ../data_gen/evaluate.py --pos 600 --seed 42
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "backend"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from app.rules.financial import RULES, run_rules  # noqa: E402
from generate import DEFAULT_COUNTS, HARD_DEFAULTS, build  # noqa: E402


def evaluate(frames, labels) -> dict[str, dict]:
    found = {(f["rule_id"], f["record_id"]) for f in run_rules(frames)}
    truth = set(zip(labels["rule_id"], labels["record_id"]))
    report = {}
    for rule in RULES:
        f = {r for r in found if r[0] == rule}
        t = {r for r in truth if r[0] == rule}
        tp = len(f & t)
        report[rule] = {
            "labels": len(t), "flagged": len(f),
            "precision": tp / len(f) if f else 1.0,
            "recall": tp / len(t) if t else 1.0,
        }
    return report


def evaluate_negatives(frames, negatives) -> dict[str, dict]:
    """For each kind of legitimate look-alike: how many the rules flag, against how many should be."""
    found = {(f["rule_id"], f["record_id"]) for f in run_rules(frames)}
    report = {}
    for kind, group in negatives.groupby("kind"):
        flagged = [(r.rule_id, r.record_id) in found for r in group.itertuples()]
        should = (group["expected"] == "flagged").tolist()
        report[kind] = {
            "records": len(group), "flagged": sum(flagged),
            "expected_flagged": sum(should),
            "as_expected": sum(f == s for f, s in zip(flagged, should)),
        }
    return report


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--pos", type=int, default=600)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--hard", action="store_true", help="plant hard negatives")
    parser.add_argument("--scale", type=int, default=1, help="multiply planted anomalies and hard negatives")
    args = parser.parse_args()

    counts = {rule: n * args.scale for rule, n in DEFAULT_COUNTS.items()}
    negatives = {kind: n * args.scale for kind, n in HARD_DEFAULTS.items()} if args.hard else None
    data = build(args.pos, args.seed, counts=counts, negatives=negatives)
    frames, labels = data.frames, data.labels
    print(f"{'rule':<24}{'labels':>7}{'flagged':>9}{'precision':>11}{'recall':>8}")
    for rule, m in evaluate(frames, labels).items():
        print(f"{rule:<24}{m['labels']:>7}{m['flagged']:>9}{m['precision']:>11.2f}{m['recall']:>8.2f}")
    if args.hard:
        print()
        print(f"{'hard negative':<28}{'records':>8}{'flagged':>9}{'expected':>10}{'as expected':>13}")
        for kind, m in evaluate_negatives(frames, data.negatives).items():
            print(f"{kind:<28}{m['records']:>8}{m['flagged']:>9}{m['expected_flagged']:>10}{m['as_expected']:>13}")


if __name__ == "__main__":
    main()
