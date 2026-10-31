"""Pipeline test for the trained triage model (app/triage/train.py) with simulated reviewers.

    cd backend && uv run python ../data_gen/evaluate_triage_model.py
    cd backend && uv run python ../data_gen/evaluate_triage_model.py --scope all --seeds 10 --train-seeds 7

THE ORACLE IS THE GENERATOR. A simulated reviewer approves a finding when labels.csv planted it and
rejects it otherwise, then about 5% of decisions are flipped. So this checks that the pipeline runs
end to end (filtering, dedup, time split, training, artifact, scoring, metrics, the beats_baseline
gate) and that the model can pick up a signal when one exists. It does NOT measure how well the
model would match real reviewers. Never use these synthetic labels to seed a production org's model.

Each seed is one dataset uploaded in a later week (seed s is reviewed in week s). Seed 1 is also
re-uploaded three days later and reviewed again, so the same findings arrive twice and deduplication
keeps the later decision. The
model trains on seeds 1..train_seeds and is tested on the later seeds.

Scopes
  queue  only findings that need review (requires_review), which is all the product lets reviewers
         decide one at a time. On hard data nearly every one is planted, so the rejects are mostly
         the flipped decisions: noise the model cannot and should not learn.
  all    every finding, as if medium and low findings were reviewed too. Not how the product works;
         it gives the pipeline look-alikes (legitimate records the rules flag) to learn from.
"""
from __future__ import annotations

import argparse
import random
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "backend"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from app.rules.financial import run_rules  # noqa: E402
from app.triage.model import load  # noqa: E402
from app.triage.queue import order_queue, order_queue_model  # noqa: E402
from app.triage.score import score_findings  # noqa: E402
from app.triage.train import KS, readiness, train  # noqa: E402
from generate import HARD_DEFAULTS, build  # noqa: E402

T0 = datetime(2026, 1, 5, 9, 0, tzinfo=timezone.utc)


def week(seed: int) -> datetime:
    return T0 + timedelta(weeks=seed - 1)


def detect(pos: int, seed: int, scope: str) -> tuple[list[dict], set]:
    data = build(pos, seed, negatives=HARD_DEFAULTS)
    findings = run_rules(data.frames)
    scores, feats = score_findings(findings, data.frames)
    rows = [{**f, "risk_score": s, "triage_features": x} for f, s, x in zip(findings, scores, feats)]
    if scope == "queue":
        rows = [r for r in rows if r["requires_review"]]
    return rows, set(zip(data.labels["rule_id"], data.labels["record_id"]))


def review(rows: list[dict], truth: set, run_id: str, start: datetime, rng: random.Random, flip: float):
    """Simulated single reviews in the fixed queue order, one minute apart."""
    out = []
    for n, f in enumerate(order_queue([{**r, "run_id": run_id} for r in rows])):
        planted = (f["rule_id"], f["record_id"]) in truth
        decision = planted if rng.random() >= flip else not planted
        out.append({**f, "status": "approved" if decision else "rejected", "review_mode": "single",
                    "reviewed_at": start + timedelta(minutes=n), "planted": planted})
    return out


def _fmt(v) -> str:
    return "-" if v is None else f"{v:.2f}"


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--pos", type=int, default=600)
    parser.add_argument("--seeds", type=int, default=20, help="datasets 1..k, one per week")
    parser.add_argument("--train-seeds", type=int, default=14, help="train on seeds 1..n, test on the rest")
    parser.add_argument("--flip", type=float, default=0.05)
    parser.add_argument("--scope", choices=("queue", "all"), default="queue")
    parser.add_argument("--trials", type=int, default=3, help="independent reviewer noise draws")
    args = parser.parse_args()

    print("ORACLE IS THE GENERATOR (labels.csv, ~{:.0%} flipped). This tests the pipeline, not real accuracy."
          .format(args.flip))
    print(f"hard data, {args.pos} POs, seeds 1..{args.seeds}, train on 1..{args.train_seeds}, "
          f"test on {args.train_seeds + 1}..{args.seeds}, scope {args.scope}, seed 1 re-uploaded in week 1")
    detected = {s: detect(args.pos, s, args.scope) for s in range(1, args.seeds + 1)}

    head = f"{'trial':>5}{'labels':>8}{'rej':>6}{'n_test':>8}"
    head += "".join(f"{f'P@{k} m/b':>13}" for k in KS) + f"{'AP m/b':>13}{'clean AP m/b':>15}{'beats':>7}"
    for trial in range(args.trials):
        rng = random.Random(1000 + trial)
        labels = []
        for s, (rows, truth) in detected.items():
            labels += review(rows, truth, f"seed{s}", week(s), rng, args.flip)
        rows, truth = detected[1]
        labels += review(rows, truth, "seed1-reupload", week(1) + timedelta(days=3), rng, args.flip)

        ready = readiness(labels)
        if trial == 0:
            print(f"usable labels {ready['n_labels']} ({ready['n_rejected']} rejected, minority rules "
                  f"{ready['minority_rules']}), excluded {ready['excluded']}")
            print(head)
        result = train(labels, split_at=week(args.train_seeds + 1))
        if not result["trained"]:
            print(f"{trial:>5}  not trained: {result['reason']}")
            continue
        m = result["metrics"]
        # Re-score the test part against the generator's truth (no flips): did it learn noise or signal?
        model = load(result["artifact"])
        until = datetime.fromisoformat(result["train_until"])
        test = [{**r, "p_confirm": model.score(r["triage_features"]),
                 "status": "approved" if r["planted"] else "rejected"}
                for r in labels if r["reviewed_at"] > until and r["run_id"] != "seed1-reupload"]
        clean_m, clean_b = _ap(order_queue_model(test)), _ap(order_queue(test))
        line = f"{trial:>5}{result['n_labels']:>8}{result['n_rejected']:>6}{m['test']['labels']:>8}"
        line += "".join(f"{_fmt(m['precision_at_k'][str(k)]['model']) + '/' + _fmt(m['precision_at_k'][str(k)]['baseline']):>13}"
                        for k in KS)
        line += f"{_fmt(m['average_precision']['model']) + '/' + _fmt(m['average_precision']['baseline']):>13}"
        line += f"{_fmt(clean_m) + '/' + _fmt(clean_b):>15}{str(m['beats_baseline']):>7}"
        print(line)
        print(f"{'':>5}  {m['beats_baseline_reason']}")
        if trial == args.trials - 1:
            top = sorted(zip(model.feature_names, model.coefficients), key=lambda kv: -abs(kv[1]))[:6]
            print("largest standardised coefficients (last trial): "
                  + ", ".join(f"{n} {c:+.2f}" for n, c in top))
            print(f"test part: {m['test']['approved']} approved, {m['test']['rejected']} rejected; "
                  f"train part: {m['train']['approved']} approved, {m['train']['rejected']} rejected")


def _ap(ordered: list[dict]) -> float | None:
    hits, total = 0, 0.0
    for n, r in enumerate(ordered, 1):
        if r["status"] == "approved":
            hits += 1
            total += hits / n
    return total / hits if hits else None


if __name__ == "__main__":
    main()
