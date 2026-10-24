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
from generate import generate  # noqa: E402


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


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--pos", type=int, default=600)
    parser.add_argument("--seed", type=int, default=42)
    args = parser.parse_args()

    frames, labels = generate(args.pos, args.seed)
    print(f"{'rule':<24}{'labels':>7}{'flagged':>9}{'precision':>11}{'recall':>8}")
    for rule, m in evaluate(frames, labels).items():
        print(f"{rule:<24}{m['labels']:>7}{m['flagged']:>9}{m['precision']:>11.2f}{m['recall']:>8.2f}")


if __name__ == "__main__":
    main()
