"""Reviewer suppressions, before and after one simulated review round (ROADMAP F). Always on --hard data.

    cd backend && uv run python ../data_gen/evaluate_suppression.py
    cd backend && uv run python ../data_gen/evaluate_suppression.py --seed-a 42 --seed-b 43 --pos 600

The oracle is the generator: a finding is a true positive when labels.csv lists it. These numbers test
the suppression pipeline on synthetic data. They are not real-world accuracy.

Round 1 runs the rules on dataset A (seed A) and simulates a reviewer who works the review queue
(requires_review findings, the only ones /findings/{id}/review accepts). The reviewer rejects every
queued finding that is not in labels.csv and ticks "suppress similar" on each rejection. The key comes
from the backend's own `match_key`, so a rejection only makes a suppression when the backend would
(today: duplicate_payment with match 'same_amount'). Round 2 applies those suppressions through the
detector's own `attach_suppressions` (add_posters, then key matching) and is scored two ways:
  upper bound   the same dataset A again: every rejected look-alike comes back and is suppressed
  cross-seed    dataset B (seed B): vendor ids V001-V060 are shared across seeds, but amounts, and
                which vendor gets which repeat order, are drawn from the seed, so keys rarely transfer

A separate what-if, labelled as such, lets the reviewer also reject medium and low findings
(duplicate_payment same_amount at medium, round_amount, off_hours_posting). The backend cannot do that:
those findings are never pending_review, so it measures the match keys, not the product.

Safety: a planted anomaly (labels.csv) must never be suppressed. The script also lists planted
duplicates that share vendor and amount with a suppression; they must stay visible because their
match is same_invoice or rekeyed_invoice and has no key.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "backend"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from app.agents.graph import attach_suppressions  # noqa: E402
from app.rules.financial import RULES, run_rules  # noqa: E402
from app.services.suppressions import MATCH_KEYS, match_key  # noqa: E402
from generate import DEFAULT_COUNTS, HARD_DEFAULTS, build  # noqa: E402

ORG = "org-sim"


class _Store:
    """Just enough of Store for attach_suppressions: the org's saved suppressions."""

    def __init__(self, rows: list[dict]):
        self.rows = rows

    def active_suppressions(self, org_id) -> list[dict]:
        return [r for r in self.rows if r["org_id"] == org_id]


def dataset(pos: int, seed: int, scale: int):
    counts = {rule: n * scale for rule, n in DEFAULT_COUNTS.items()}
    return build(pos, seed, counts=counts, negatives={k: n * scale for k, n in HARD_DEFAULTS.items()})


def detect(data, suppressions: list[dict]) -> list[dict]:
    """The detector's rule and suppression steps (scoring and explanations do not affect suppression)."""
    findings = run_rules(data.frames)
    outcome = attach_suppressions(findings, data.frames, _Store(suppressions), ORG)
    if outcome.startswith("failed"):
        raise SystemExit(f"attach_suppressions failed: {outcome}")
    return findings


def review_round(data, findings: list[dict], reviewable) -> tuple[list[dict], dict]:
    """The oracle reviewer: reject what labels.csv does not list, tick 'suppress similar' on every
    rejection, keep only rejections the backend would turn into a suppression (same key, deduplicated
    as create_from_rejection does)."""
    truth = set(zip(data.labels["rule_id"], data.labels["record_id"]))
    rows, seen, stats = [], set(), {"reviewed": 0, "rejected": 0, "ticked_no_key": 0}
    for f in findings:
        if not reviewable(f):
            continue
        stats["reviewed"] += 1
        if (f["rule_id"], f["record_id"]) in truth:
            continue
        stats["rejected"] += 1
        key = match_key(f["rule_id"], f["evidence"])
        if key is None:
            stats["ticked_no_key"] += 1
            continue
        ident = (f["rule_id"], tuple(sorted(key.items())))
        if ident not in seen:
            seen.add(ident)
            rows.append({"id": f"S{len(rows) + 1}", "org_id": ORG, "rule_id": f["rule_id"], "match": key,
                         "from": f["record_id"]})
    return rows, stats


def score(data, findings: list[dict]) -> dict[str, dict]:
    truth = set(zip(data.labels["rule_id"], data.labels["record_id"]))
    out = {}
    for rule in RULES:
        mine = [f for f in findings if f["rule_id"] == rule]
        shown = {f["record_id"] for f in mine if not f.get("suppressed")}
        queue = {f["record_id"] for f in mine if f["requires_review"] and not f.get("suppressed")}
        t = {r for k, r in truth if k == rule}
        out[rule] = {
            "labels": len(t), "flagged": len(shown), "suppressed": sum(bool(f.get("suppressed")) for f in mine),
            "precision": len(shown & t) / len(shown) if shown else 1.0,
            "recall": len(shown & t) / len(t) if t else 1.0,
            "queue": len(queue), "queue_precision": len(queue & t) / len(queue) if queue else None,
        }
    return out


def safety(data, findings: list[dict], suppressions: list[dict]) -> tuple[list[dict], list[dict]]:
    """Planted anomalies that were suppressed (must be none), and planted duplicates that share vendor
    and amount with a suppression (must not be suppressed: their match is not same_amount)."""
    truth = set(zip(data.labels["rule_id"], data.labels["record_id"]))
    planted = [f for f in findings if (f["rule_id"], f["record_id"]) in truth]
    hidden = [f for f in planted if f.get("suppressed")]
    dup_keys = {(s["match"]["vendor_id"], s["match"]["amount"]) for s in suppressions
                if s["rule_id"] == "duplicate_payment"}
    near = [f for f in planted if f["rule_id"] == "duplicate_payment"
            and (str(f["evidence"].get("vendor_id")), round(float(f["evidence"].get("amount", 0)), 2)) in dup_keys]
    return hidden, near


def _p(value) -> str:
    return "-" if value is None else f"{value:.2f}"


def table(before: dict, after: dict, rules) -> None:
    print(f"  {'rule':<28}{'labels':>7} | {'flag':>5}{'supp':>5}{'prec':>6}{'rec':>6}{'q':>4}{'q prec':>7}"
          f" | {'flag':>5}{'supp':>5}{'prec':>6}{'rec':>6}{'q':>4}{'q prec':>7}")
    for rule in rules:
        b, a = before[rule], after[rule]
        cells = [f"{m['flagged']:>5}{m['suppressed']:>5}{m['precision']:>6.2f}{m['recall']:>6.2f}"
                 f"{m['queue']:>4}{_p(m['queue_precision']):>7}" for m in (b, a)]
        mark = "  *" if (b["flagged"], b["suppressed"]) != (a["flagged"], a["suppressed"]) else ""
        print(f"  {rule:<28}{b['labels']:>7} | {cells[0]} | {cells[1]}{mark}")


def scenario(title: str, data_a, data_b, reviewable, rules) -> int:
    """One review round on A, then A again (upper bound) and B (cross-seed). Returns planted anomalies hidden."""
    print(f"== {title}")
    first = detect(data_a, [])
    rows, stats = review_round(data_a, first, reviewable)
    print(f"  round 1 on A: reviewed {stats['reviewed']}, rejected {stats['rejected']}, "
          f"rejections with no match key {stats['ticked_no_key']}, suppressions created {len(rows)}")
    for s in rows:
        print(f"    {s['id']} {s['rule_id']} {s['match']} (from rejected {s['from']})")
    defects = 0
    for name, data in (("upper bound: same dataset A", data_a), ("cross-seed: dataset B", data_b)):
        before = detect(data, [])
        after = detect(data, rows)
        print(f"  {name}   columns: before | after   (* = changed; q = review queue)")
        table(score(data, before), score(data, after), rules)
        hidden, near = safety(data, after, rows)
        defects += len(hidden)
        print(f"  SAFETY planted anomalies suppressed: {len(hidden)}"
              + ("" if not hidden else "   DEFECT: " + ", ".join(
                  f"{f['rule_id']} {f['record_id']} {match_key(f['rule_id'], f['evidence'])}" for f in hidden)))
        print(f"  planted duplicates sharing vendor and amount with a suppression: {len(near)}"
              + "".join(f"\n    {f['record_id']} match={f['evidence'].get('match')} "
                        f"suppressed={bool(f.get('suppressed'))}" for f in near))
    print()
    return defects


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--pos", type=int, default=600)
    parser.add_argument("--seed-a", type=int, default=42)
    parser.add_argument("--seed-b", type=int, default=43)
    parser.add_argument("--scale", type=int, default=1)
    args = parser.parse_args()
    data_a, data_b = dataset(args.pos, args.seed_a, args.scale), dataset(args.pos, args.seed_b, args.scale)

    print(f"hard data, {args.pos} POs, seed A {args.seed_a}, seed B {args.seed_b}. Oracle = labels.csv from the "
          "generator, so this tests the pipeline, not real-world accuracy.")
    print(f"suppressible rules (backend MATCH_KEYS): {', '.join(MATCH_KEYS)}")
    print()
    rules = list(RULES)
    defects = scenario("Review queue (what the backend allows: pending_review findings only)",
                       data_a, data_b, lambda f: f["requires_review"], rules)
    defects += scenario("WHAT-IF, not possible in the product: reviewer also rejects medium and low findings",
                        data_a, data_b, lambda f: True, list(MATCH_KEYS))
    if defects:
        print(f"DEFECT: {defects} planted anomalies were suppressed across the runs above.")


if __name__ == "__main__":
    main()
