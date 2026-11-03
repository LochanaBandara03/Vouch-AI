"""Evidence-and-challenge stage (investigator, skeptic, adjudicator) against the answer key. Always --hard data.

    cd backend && uv run python ../data_gen/evaluate_challenge.py                    # no model: the fallback
    cd backend && uv run python ../data_gen/evaluate_challenge.py --llm --limit 30   # also the real model, if a key exists
    cd backend && uv run python ../data_gen/evaluate_challenge.py --seeds 42,43,44 --scale 2 --json out.json

Truth comes from the generator: a finding is REAL when labels.csv lists it, a HARD NEGATIVE when
negatives.csv lists it (a legitimate look-alike the rules flag), and UNLABELLED otherwise (for example a
payment_outlier). It tests the agents on synthetic data, not real-world accuracy.

The questions:
  correct clear   hard negatives the adjudicator marks likely_false_positive (higher is better)
  wrong clear     real anomalies the adjudicator marks likely_false_positive (must stay near 0)
  confirm         real anomalies marked likely_true
  skeptic raised  findings where the skeptic's code checks found a legitimate explanation. This is not a
                  recommendation; it shows how well the code checks separate look-alikes from real anomalies.

Scopes:
  queue    pending_review findings, the only ones the product challenges
  what-if  every flagged finding. Not possible in the product (medium and low findings are not challenged);
           shown because the queue holds very few hard negatives.

Without a model the adjudicator always answers 'unsure', so correct clear and wrong clear are 0 by
construction. Model numbers are printed only when --llm was given and the model actually loaded.
"""
from __future__ import annotations

import argparse
import copy
import json
import os
import sys
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "backend"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from app.agents.challenge import challenge_finding, model_name  # noqa: E402
from app.agents.explain import explain  # noqa: E402
from app.agents.graph import attach_triage  # noqa: E402
from app.rules.financial import run_rules  # noqa: E402
from app.services.evidence import FrameEvidenceSource  # noqa: E402
from app.services.suppressions import add_posters  # noqa: E402
from generate import DEFAULT_COUNTS, HARD_DEFAULTS, build  # noqa: E402

ORG = "org-eval"
CLASSES = ("real", "hard_negative", "unlabelled")


def detected(pos: int, seed: int, scale: int):
    """Findings as the detector saves them (explanation, risk score, posted_by), with truth attached."""
    data = build(pos, seed, counts={r: n * scale for r, n in DEFAULT_COUNTS.items()},
                 negatives={k: n * scale for k, n in HARD_DEFAULTS.items()})
    findings = run_rules(data.frames)
    for n, f in enumerate(findings):
        f["id"] = f"s{seed}-f{n:04d}"
        f["explanation"] = explain(f)
    attach_triage(findings, data.frames)
    add_posters(findings, data.frames)
    real = set(zip(data.labels["rule_id"], data.labels["record_id"]))
    negative = dict(((r.rule_id, r.record_id), r.kind) for r in data.negatives.itertuples())
    for f in findings:
        key = (f["rule_id"], f["record_id"])
        f["status"] = "pending_review" if f["requires_review"] else "open"
        f["_truth"] = "real" if key in real else "hard_negative" if key in negative else "unlabelled"
        f["_kind"] = negative.get(key)
    return data, findings


def sample(findings: list[dict], limit: int) -> list[dict]:
    """For the model, which costs calls: every hard negative first, then real anomalies one rule at a time."""
    negatives = [f for f in findings if f["_truth"] == "hard_negative"]
    by_rule: dict[str, list[dict]] = defaultdict(list)
    for f in findings:
        if f["_truth"] == "real":
            by_rule[f["rule_id"]].append(f)
    real = []
    while any(by_rule.values()):
        for rule in sorted(by_rule):
            if by_rule[rule]:
                real.append(by_rule[rule].pop(0))
    return (negatives + real)[:limit]


def challenge_all(findings: list[dict], source, llm) -> tuple[list[dict], int]:
    """(rows, findings changed). Each finding is compared with a deep copy taken before its challenge."""
    rows, changed = [], 0
    for f in findings:
        before = copy.deepcopy(f)
        row = challenge_finding({k: v for k, v in f.items() if not k.startswith("_")}, source, llm)
        changed += f != before
        rows.append({**row, "_truth": f["_truth"], "_kind": f["_kind"], "_queued": f["status"] == "pending_review"})
    return rows, changed


def score(rows: list[dict]) -> dict:
    out = {}
    for cls in CLASSES:
        mine = [r for r in rows if r["_truth"] == cls]
        rec = Counter(r["recommendation"] for r in mine)
        out[cls] = {"n": len(mine), **{k: rec.get(k, 0) for k in ("likely_true", "likely_false_positive", "unsure")},
                    "raised": sum(bool(r["arguments"]) for r in mine),
                    "raised_code": sum(any(a["source"] == "code" for a in r["arguments"]) for r in mine),
                    "guarded": sum(bool(r["guard"]) for r in mine)}
    neg, real = out["hard_negative"], out["real"]
    cleared = neg["likely_false_positive"] + real["likely_false_positive"]
    out["rates"] = {
        "correct_clear": neg["likely_false_positive"] / neg["n"] if neg["n"] else None,
        "wrong_clear": real["likely_false_positive"] / real["n"] if real["n"] else None,
        "confirm": real["likely_true"] / real["n"] if real["n"] else None,
        "clear_precision": neg["likely_false_positive"] / cleared if cleared else None,
        "raised_on_negatives": neg["raised"] / neg["n"] if neg["n"] else None,
        "raised_on_real": real["raised"] / real["n"] if real["n"] else None,
    }
    return out


def per_rule(rows: list[dict]) -> dict[str, dict]:
    out: dict[str, dict] = {}
    for r in rows:
        if r["_truth"] == "unlabelled":
            continue
        m = out.setdefault(r["rule_id"], {"real": 0, "real_lfp": 0, "real_lt": 0, "real_raised": 0,
                                          "neg": 0, "neg_lfp": 0, "neg_lt": 0, "neg_raised": 0})
        p = "real" if r["_truth"] == "real" else "neg"
        m[p] += 1
        m[f"{p}_lfp"] += r["recommendation"] == "likely_false_positive"
        m[f"{p}_lt"] += r["recommendation"] == "likely_true"
        m[f"{p}_raised"] += bool(r["arguments"])
    return dict(sorted(out.items()))


def kinds(rows: list[dict]) -> dict[str, Counter]:
    out: dict[str, Counter] = {"real": Counter(), "hard_negative": Counter()}
    for r in rows:
        if r["_truth"] in out:
            for a in r["arguments"]:
                out[r["_truth"]][a["kind"]] += 1
    return out


def _r(x) -> str:
    return "-" if x is None else f"{x:.2f}"


def render(title: str, rows: list[dict]) -> list[str]:
    s = score(rows)
    out = [f"== {title}: {len(rows)} findings"]
    out.append(f"  {'class':<15}{'n':>5}{'likely_true':>13}{'likely_FP':>11}{'unsure':>8}{'skeptic raised':>16}{'guarded':>9}")
    for cls in CLASSES:
        m = s[cls]
        out.append(f"  {cls:<15}{m['n']:>5}{m['likely_true']:>13}{m['likely_false_positive']:>11}{m['unsure']:>8}"
                   f"{m['raised']:>16}{m['guarded']:>9}")
    rt = s["rates"]
    out.append(f"  correct clear (hard negatives -> likely_FP) {_r(rt['correct_clear'])}   "
               f"wrong clear (real -> likely_FP) {_r(rt['wrong_clear'])}   confirm (real -> likely_true) "
               f"{_r(rt['confirm'])}   likely_FP precision {_r(rt['clear_precision'])}")
    out.append(f"  skeptic raised an explanation: hard negatives {_r(rt['raised_on_negatives'])}, "
               f"real anomalies {_r(rt['raised_on_real'])}")
    out.append(f"  {'rule':<28}{'real':>5}{'->FP':>6}{'->true':>7}{'raised':>7} |{'neg':>4}{'->FP':>6}{'->true':>7}"
               f"{'raised':>7}")
    for rule, m in per_rule(rows).items():
        out.append(f"  {rule:<28}{m['real']:>5}{m['real_lfp']:>6}{m['real_lt']:>7}{m['real_raised']:>7} |"
                   f"{m['neg']:>4}{m['neg_lfp']:>6}{m['neg_lt']:>7}{m['neg_raised']:>7}")
    k = kinds(rows)
    out.append("  explanation kinds raised: hard negatives " + (", ".join(f"{a} {n}" for a, n in sorted(k["hard_negative"].items())) or "none")
               + "; real " + (", ".join(f"{a} {n}" for a, n in sorted(k["real"].items())) or "none"))
    return out


def load_llm(want: bool):
    """(llm, why it is off or None)."""
    if not want:
        return None, "--llm not given"
    model, key = os.environ.get("LLM_MODEL"), os.environ.get("GROQ_API_KEY")
    try:
        from app.core.config import get_settings

        s = get_settings()
        model, key = s.llm_model, s.groq_api_key
    except Exception:  # noqa: BLE001  settings need DATABASE_URL; this script does not
        pass
    if not model:
        return None, "LLM_MODEL is not set"
    if model.startswith("groq:") and not key:
        return None, "GROQ_API_KEY is not set"
    from app.agents.llm import get_llm

    llm = get_llm(model, key)
    return llm, None if llm is not None else f"could not load {model!r}"


def run(pos: int, seeds: list[int], scale: int, llm=None, limit: int = 30) -> dict:
    results = {"rules": [], "llm": [], "changed": 0, "model": model_name(llm)}
    for seed in seeds:
        data, findings = detected(pos, seed, scale)
        source = FrameEvidenceSource(data.frames, ORG, f"seed-{seed}")
        rows, changed = challenge_all(findings, source, None)
        results["rules"] += rows
        results["changed"] += changed
        if llm is not None:
            rows, changed = challenge_all(sample(findings, limit), source, llm)
            results["llm"] += rows
            results["changed"] += changed
    return results


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--pos", type=int, default=600)
    parser.add_argument("--seeds", default="42,43,44")
    parser.add_argument("--scale", type=int, default=1)
    parser.add_argument("--llm", action="store_true", help="also run the real model on a sample, if a key exists")
    parser.add_argument("--limit", type=int, default=30, help="findings per seed sent to the model (each uses up to 6 calls)")
    parser.add_argument("--json", help="write every row to this file")
    args = parser.parse_args()
    seeds = [int(s) for s in args.seeds.split(",") if s.strip()]

    llm, why = load_llm(args.llm)
    res = run(args.pos, seeds, args.scale, llm, args.limit)
    print(f"hard data, {args.pos} POs, seeds {seeds}, scale {args.scale}. Truth = labels.csv and negatives.csv from the "
          "generator, so this tests the agents, not real-world accuracy.")
    print(f"findings changed by the challenge stage: {res['changed']} (must be 0)")
    print()
    print("DETERMINISTIC FALLBACK (no model). The adjudicator answers 'unsure' by design.")
    rows = res["rules"]
    for line in render("queue (product scope)", [r for r in rows if r["_queued"]]):
        print(line)
    for line in render("what-if: every flagged finding (not possible in the product)", rows):
        print(line)
    print()
    if llm is None:
        print(f"MODEL: not run ({why}). No model results are reported.")
    else:
        rows = res["llm"]
        modes = Counter(r["mode"] for r in rows)
        print(f"MODEL {res['model']}: sample of up to {args.limit} findings per seed (hard negatives first, then real "
              f"anomalies by rule). Rows that used the model: {modes.get('llm', 0)} of {len(rows)}.")
        for line in render("queue (product scope), model sample", [r for r in rows if r["_queued"]]):
            print(line)
        for line in render("what-if: model sample, any severity", rows):
            print(line)
        bad = [r for r in rows if r["_truth"] == "real" and r["recommendation"] == "likely_false_positive"]
        for r in bad[:10]:
            print(f"  WRONG CLEAR {r['rule_id']} {r['evidence'].get('record_id')}: {r['reasoning']}")
    if args.json:
        Path(args.json).parent.mkdir(parents=True, exist_ok=True)
        Path(args.json).write_text(json.dumps(res, indent=2, default=str), encoding="utf-8")
        print(f"wrote {args.json}")


if __name__ == "__main__":
    main()
