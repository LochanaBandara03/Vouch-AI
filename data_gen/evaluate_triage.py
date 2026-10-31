"""Does the risk-score order put planted anomalies first? Always on --hard data (with look-alikes).

    cd backend && uv run python ../data_gen/evaluate_triage.py
    cd backend && uv run python ../data_gen/evaluate_triage.py --seeds 42 --pos 800

For each ordering of the findings, averaged over the seeds:
  P@k          share of the first k findings that are planted anomalies (labels.csv)
  rank anom    mean 1-based position of planted anomalies
  rank alike   mean position of legitimate look-alikes the rules are expected to flag (negatives.csv)
  above        share of (anomaly, look-alike) pairs where the anomaly comes first; 0.50 is chance
Two scopes: the review queue (requires_review findings, what a reviewer works through) and every
finding in the run. The per-rule table repeats `above` inside each rule that has look-alikes,
which is where ordering has to do its work: across rules, severity already separates most of them.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path
from statistics import mean

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "backend"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from app.rules.financial import run_rules  # noqa: E402
from app.triage.queue import SEVERITY_RANK, order_queue  # noqa: E402
from app.triage.score import score_findings  # noqa: E402
from generate import DEFAULT_COUNTS, HARD_DEFAULTS, build  # noqa: E402

KS = (5, 10, 20)
ORDERINGS = {
    "record id (current queue)": lambda fs: sorted(fs, key=lambda f: (f["record_id"], f["rule_id"])),
    "severity, record id": lambda fs: sorted(fs, key=lambda f: (SEVERITY_RANK[f["severity"]], f["record_id"],
                                                                 f["rule_id"])),
    "risk score (triage)": order_queue,
}


def _metrics(ordered: list[dict], truth: set, alike: set) -> dict:
    keys = [(f["rule_id"], f["record_id"]) for f in ordered]
    out = {f"p@{k}": sum(key in truth for key in keys[:k]) / min(k, len(keys)) if keys else 0.0 for k in KS}
    anomalies = [n for n, key in enumerate(keys, 1) if key in truth]
    lookalikes = [n for n, key in enumerate(keys, 1) if key in alike]
    out["rank_anom"] = mean(anomalies) if anomalies else None
    out["rank_alike"] = mean(lookalikes) if lookalikes else None
    pairs = [a < b for a in anomalies for b in lookalikes]
    out["above"] = sum(pairs) / len(pairs) if pairs else None
    out["size"], out["anom"], out["alike"] = len(keys), len(anomalies), len(lookalikes)
    return out


def run_seed(pos: int, seed: int, scale: int) -> tuple[dict, dict]:
    counts = {rule: n * scale for rule, n in DEFAULT_COUNTS.items()}
    data = build(pos, seed, counts=counts, negatives={k: n * scale for k, n in HARD_DEFAULTS.items()})
    findings = run_rules(data.frames)
    scores, _ = score_findings(findings, data.frames)
    scored = [{**f, "risk_score": s, "run_id": "run"} for f, s in zip(findings, scores)]
    truth = set(zip(data.labels["rule_id"], data.labels["record_id"]))
    neg = data.negatives[data.negatives["expected"] == "flagged"]
    alike = set(zip(neg["rule_id"], neg["record_id"])) - truth
    scopes = {"review queue": [f for f in scored if f["requires_review"]], "all findings": scored}
    table = {(scope, name): _metrics(order(fs), truth, alike)
             for scope, fs in scopes.items() for name, order in ORDERINGS.items()}
    per_rule = {}
    for rule in sorted({r for r, _ in alike}):
        mine = [f for f in scored if f["rule_id"] == rule]
        per_rule[rule] = {name: _metrics(order(mine), truth, alike) for name, order in ORDERINGS.items()}
    return table, per_rule


def _avg(rows: list[dict], key: str) -> str:
    values = [r[key] for r in rows if r[key] is not None]
    return f"{mean(values):.2f}" if values else "-"


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--pos", type=int, default=600)
    parser.add_argument("--seeds", default="1,2,3,7,11,42")
    parser.add_argument("--scale", type=int, default=1)
    args = parser.parse_args()
    seeds = [int(s) for s in args.seeds.split(",")]
    results = [run_seed(args.pos, s, args.scale) for s in seeds]

    print(f"hard data, {args.pos} POs, seeds {','.join(map(str, seeds))} (means across seeds)")
    head = f"{'scope':<14}{'ordering':<28}{'size':>6}{'anom':>6}{'alike':>6}"
    head += "".join(f"{f'P@{k}':>7}" for k in KS) + f"{'rank anom':>11}{'rank alike':>12}{'above':>7}"
    print(head)
    for key in results[0][0]:
        rows = [r[0][key] for r in results]
        line = f"{key[0]:<14}{key[1]:<28}{_avg(rows, 'size'):>6}{_avg(rows, 'anom'):>6}{_avg(rows, 'alike'):>6}"
        line += "".join(f"{_avg(rows, f'p@{k}'):>7}" for k in KS)
        line += f"{_avg(rows, 'rank_anom'):>11}{_avg(rows, 'rank_alike'):>12}{_avg(rows, 'above'):>7}"
        print(line)

    print()
    print("within one rule: share of (anomaly, look-alike) pairs with the anomaly first; 0.50 is chance")
    print(f"{'rule':<22}{'anom':>6}{'alike':>6}" + "".join(f"{name:>28}" for name in ORDERINGS))
    for rule in results[0][1]:
        rows = {name: [r[1][rule][name] for r in results if rule in r[1]] for name in ORDERINGS}
        first = next(iter(rows.values()))
        print(f"{rule:<22}{_avg(first, 'anom'):>6}{_avg(first, 'alike'):>6}"
              + "".join(f"{_avg(rows[name], 'above'):>28}" for name in ORDERINGS))


if __name__ == "__main__":
    main()
