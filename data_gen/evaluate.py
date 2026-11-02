"""Precision / recall of the audit rules against the answer key, then the statistical layer.

    cd backend && uv run python ../data_gen/evaluate.py --pos 600 --seed 42
    cd backend && uv run python ../data_gen/evaluate.py --hard
    cd backend && uv run python ../data_gen/evaluate.py --population     # adds the Benford classes table

Sections:
  1. Precision and recall per deterministic rule (labels.csv is the answer key).
  2. Hard-negative handling per kind (--hard).
  3. payment_outlier COVERAGE. There are no outlier labels, so this is coverage, not precision: the share
     of each labelled rule's planted payments that the Isolation Forest also marks as outliers (before
     deduplication), the outlier rate on clean payments, the outliers left after deduplication that match
     no label (the extra review burden), and a determinism check (two builds, same seed, same ids).
  4. Benford on this dataset (skipped under 1,000 amounts), and with --population the classes for an
     out_large-sized dataset, clean and with fabricated amounts.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "backend"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from app.rules import statistical  # noqa: E402
from app.rules.financial import RULES, is_statistical, run_rules  # noqa: E402
from generate import DEFAULT_COUNTS, HARD_DEFAULTS, build  # noqa: E402

LABELLED_RULES = [r for r in RULES if not is_statistical(r)]

# data_gen/out_large/spec.json, fixed here so the table does not depend on an untracked folder.
OUT_LARGE = {
    "pos": 2500, "seed": 202,
    "counts": {rule: n * 3 for rule, n in DEFAULT_COUNTS.items()},
    "negatives": {"month_end_weekend_postings": 24, "repeat_orders": 15, "within_tolerance_variance": 50,
                  "instalments": 18, "at_limit_approvals": 18, "recurring_rent": 12, "late_evening_logins": 45,
                  "delegated_approvals": 48, "legitimate_bank_changes": 60},
}
FABRICATED_SWEEP = (0, 150, 300, 450)


def evaluate(frames, labels, findings=None) -> dict[str, dict]:
    """Per labelled (deterministic) rule. payment_outlier has no labels and is left out: see coverage."""
    found = {(f["rule_id"], f["record_id"]) for f in (findings if findings is not None else run_rules(frames))}
    truth = set(zip(labels["rule_id"], labels["record_id"]))
    report = {}
    for rule in LABELLED_RULES:
        f = {r for r in found if r[0] == rule}
        t = {r for r in truth if r[0] == rule}
        tp = len(f & t)
        report[rule] = {
            "labels": len(t), "flagged": len(f),
            "precision": tp / len(f) if f else 1.0,
            "recall": tp / len(t) if t else 1.0,
        }
    return report


def evaluate_negatives(frames, negatives, findings=None) -> dict[str, dict]:
    """For each kind of legitimate look-alike: how many the rules flag, against how many should be."""
    found = {(f["rule_id"], f["record_id"]) for f in (findings if findings is not None else run_rules(frames))}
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


def label_payments(frames, labels) -> dict[str, set[str]]:
    """Payment ids behind each labelled rule: the payment itself, the payments on a labelled invoice, the
    payment of a labelled journal entry, every payment to a labelled vendor."""
    p, j = frames["payments"], frames["journal_entries"]
    by_invoice = p.dropna(subset=["invoice_id"]).groupby("invoice_id")["payment_id"].apply(set).to_dict()
    by_vendor = p.groupby("vendor_id")["payment_id"].apply(set).to_dict()
    entry = dict(zip(j["entry_id"], j["payment_id"]))
    out: dict[str, set[str]] = {}
    for r in labels.itertuples():
        ids = {"payment": lambda i: {i}, "invoice": lambda i: by_invoice.get(i, set()),
               "journal_entry": lambda i: {entry[i]} if i in entry else set(),
               "vendor": lambda i: by_vendor.get(i, set())}[r.record_type](r.record_id)
        out.setdefault(r.rule_id, set()).update(ids)
    return out


def outlier_coverage(data, findings, rebuild=None) -> dict:
    """Coverage of payment_outlier. `rebuild` returns the same dataset built again (determinism check)."""
    raw = statistical.detect_outliers(data.frames)
    outliers = {f["record_id"] for f in raw.findings}
    kept = [f for f in findings if is_statistical(f["rule_id"])]
    planted = label_payments(data.frames, data.labels)
    labelled = set().union(*planted.values()) if planted else set()
    payments = set(data.frames["payments"]["payment_id"])
    clean = payments - labelled
    unlabelled = [f for f in kept if f["record_id"] not in labelled]
    again = statistical.detect_outliers(data.frames)
    rebuilt = statistical.detect_outliers(rebuild().frames) if rebuild else again
    same = ([(f["record_id"], f["confidence"]) for f in raw.findings]
            == [(f["record_id"], f["confidence"]) for f in again.findings]
            == [(f["record_id"], f["confidence"]) for f in rebuilt.findings])
    return {
        "note": raw.note, "payments": len(payments), "threshold": raw.threshold, "outliers": len(outliers),
        "by_rule": {rule: {"planted_payments": len(ids), "in_outliers": len(ids & outliers),
                           "share": len(ids & outliers) / len(ids) if ids else None}
                    for rule, ids in sorted(planted.items())},
        "clean_payments": len(clean), "clean_outliers": len(clean & outliers),
        "clean_rate": len(clean & outliers) / len(clean) if clean else None,
        "kept": len(kept), "deduplicated": len(outliers) - len(kept),
        "unlabelled": len(unlabelled), "unlabelled_review": sum(f["requires_review"] for f in unlabelled),
        "review": sum(f["requires_review"] for f in kept), "deterministic": same,
    }


def benford_row(label: str, result: dict, expected: str) -> str:
    if result["status"] != "done":
        return f"{label:<34}{result['n']:>7}  skipped (needs {result['min_payments']:,})"
    ok = result["class"] in expected.split(" or ")
    return (f"{label:<34}{result['n']:>7}{result['mad']:>9.5f}{result['sampling_mad']:>10.5f}  {result['class']:<14}"
            f"{result['first_digit_mad']:>8.4f}  {result['first_digit_class']:<14}{expected:<22}{'yes' if ok else 'NO'}")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--pos", type=int, default=600)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--hard", action="store_true", help="plant hard negatives")
    parser.add_argument("--scale", type=int, default=1, help="multiply planted anomalies and hard negatives")
    parser.add_argument("--fabricated", type=int, default=0, help="plant N invented amounts (Benford)")
    parser.add_argument("--population", action="store_true",
                        help="also print Benford classes for an out_large-sized dataset, clean and fabricated")
    args = parser.parse_args()

    counts = {rule: n * args.scale for rule, n in DEFAULT_COUNTS.items()}
    negatives = {kind: n * args.scale for kind, n in HARD_DEFAULTS.items()} if args.hard else None
    def rebuild():
        return build(args.pos, args.seed, counts=counts, negatives=negatives, fabricated=args.fabricated)

    data = rebuild()
    frames, labels = data.frames, data.labels
    findings = run_rules(frames)
    print(f"{'rule':<28}{'labels':>7}{'flagged':>9}{'precision':>11}{'recall':>8}")
    for rule, m in evaluate(frames, labels, findings).items():
        print(f"{rule:<28}{m['labels']:>7}{m['flagged']:>9}{m['precision']:>11.2f}{m['recall']:>8.2f}")
    if args.hard:
        print()
        print(f"{'hard negative':<28}{'records':>8}{'flagged':>9}{'expected':>10}{'as expected':>13}")
        for kind, m in evaluate_negatives(frames, data.negatives, findings).items():
            print(f"{kind:<28}{m['records']:>8}{m['flagged']:>9}{m['expected_flagged']:>10}{m['as_expected']:>13}")

    print()
    print("payment_outlier COVERAGE (no outlier labels exist, so this is coverage, not precision)")
    c = outlier_coverage(data, findings, rebuild)
    if c["note"]:
        print(f"  {c['note']}")
    else:
        print(f"  {c['payments']} payments, threshold score {c['threshold']}, {c['outliers']} outliers before "
              f"deduplication")
        print(f"  {'labelled rule':<28}{'planted payments':>17}{'in outliers':>13}{'share':>8}")
        for rule, m in c["by_rule"].items():
            share = "-" if m["share"] is None else f"{m['share']:.2f}"
            print(f"  {rule:<28}{m['planted_payments']:>17}{m['in_outliers']:>13}{share:>8}")
        print(f"  outlier rate on clean payments: {c['clean_outliers']} of {c['clean_payments']} "
              f"= {c['clean_rate']:.4f}")
        print(f"  after deduplication: {c['kept']} kept ({c['review']} need review), {c['deduplicated']} dropped "
              f"as already flagged by a deterministic rule")
        print(f"  review burden: {c['unlabelled']} kept outliers match no label ({c['unlabelled_review']} of them "
              f"need review)")
    print(f"  determinism (same frames twice, and a second build with the same seed): "
          f"{'identical' if c['deterministic'] else 'DIFFERENT'}")

    print()
    head = (f"{'dataset':<34}{'n':>7}{'MAD':>9}{'sampling':>10}  {'class':<14}{'1st MAD':>8}  {'1st class':<14}"
            f"{'expected':<22}{'as expected'}")
    print("Benford first-two-digit test (bands 0.0012 / 0.0018 / 0.0022; 'sampling' = the MAD a perfectly")
    print("Benford population of this size shows from sampling alone)")
    print(head)
    expected = data.population["expected_class"].iloc[0]
    print(benford_row(f"this dataset ({args.pos} POs, seed {args.seed})", statistical.benford(frames), expected))
    if args.population:
        for n in FABRICATED_SWEEP:
            d = build(OUT_LARGE["pos"], OUT_LARGE["seed"], counts=OUT_LARGE["counts"],
                      negatives=OUT_LARGE["negatives"], fabricated=n)
            name = f"out_large, {n} fabricated" if n else "out_large, clean"
            print(benford_row(name, statistical.benford(d.frames), d.population["expected_class"].iloc[0]))
        d1 = build(OUT_LARGE["pos"], OUT_LARGE["seed"], counts=OUT_LARGE["counts"], negatives=OUT_LARGE["negatives"])
        same = statistical.benford(d1.frames) == statistical.benford(
            build(OUT_LARGE["pos"], OUT_LARGE["seed"], counts=OUT_LARGE["counts"], negatives=OUT_LARGE["negatives"]).frames)
        print(f"determinism (two builds, same seed): {'identical' if same else 'DIFFERENT'}")


if __name__ == "__main__":
    main()
