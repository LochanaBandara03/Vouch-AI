"""Measures the agents, not only the rules: citation accuracy, planner and reporter with and
without an LLM, stage latency, and (with --db) reviewer agreement on real runs.

    cd backend && uv run python ../data_gen/evaluate_agents.py
    cd backend && uv run python ../data_gen/evaluate_agents.py --db --json ../data_gen/results.json

The LLM sections run only when LLM_MODEL and GROQ_API_KEY are set. Nothing here writes to the database.
"""
from __future__ import annotations

import argparse
import json
import re
import statistics
import sys
import tempfile
import time
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "backend"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from app.agents.compliance import (  # noqa: E402
    CITES, Embedder, citations_for, ingest_policy, load_policy, query_text,
)
from app.agents.explain import explain  # noqa: E402
from app.agents.planner import plan_audit  # noqa: E402
from app.agents.reporter import _facts, _numbers, template_report, write_report  # noqa: E402
from app.rules.financial import RULES, run_rules  # noqa: E402
from app.services.policy_index import PolicyIndex  # noqa: E402
from app.services.store import summarize  # noqa: E402
from generate import HARD_DEFAULTS, build  # noqa: E402

# The clause that states the condition each rule tests, written from the policy text.
# An answer counts as correct when it is the top citation (top-1) or one of the two cited (top-2).
GOLD = {
    "duplicate_payment": "6.1",         # same vendor and amount within 7 days
    "segregation_of_duties": "5.5",     # creator and approver are different people
    "approval_limit_breach": "5.3",     # approver must not exceed their own limit
    "ghost_vendor": "2.3",              # vendor paid with no purchase order
    "invoice_po_mismatch": "4.3",       # variance above the 5 percent tolerance
    "unrecorded_payment": "7.1",        # payment without a journal entry
    "off_hours_posting": "8.1",         # posting outside business hours
    "split_payment": "5.2",             # no splitting to stay under an approval limit
    "round_amount": "4.6",              # exact round-sum invoices
    "bank_change_before_payment": "2.5",  # no payment soon after a bank detail change
    "approval_log_mismatch": "5.7",     # approval recorded in the system log
    "approval_after_payment": "5.6",    # approval before release
    "employee_vendor_match": "2.13",    # conflicts of interest: vendor shares an employee's account
}

# Scope text an auditor might type, and the checks a careful planner should choose.
ALL = set(RULES)
PLANNER_CASES: list[tuple[str, set[str]]] = [
    ("", ALL),
    ("full audit of everything", ALL),
    ("check for duplicate payments", {"duplicate_payment"}),
    ("payments approved by the person who created them", {"segregation_of_duties"}),
    ("approvals above the approver's limit", {"approval_limit_breach"}),
    ("payments to vendors we have no purchase orders for", {"ghost_vendor"}),
    ("invoices that do not match their purchase order", {"invoice_po_mismatch"}),
    ("payments missing from the ledger", {"unrecorded_payment"}),
    ("weekend and night-time postings", {"off_hours_posting"}),
    ("payment approval controls", {"approval_limit_breach", "segregation_of_duties"}),
    ("ledger completeness and after-hours activity", {"unrecorded_payment", "off_hours_posting"}),
    ("vendor fraud: double payments and fake vendors", {"duplicate_payment", "ghost_vendor"}),
    ("is anyone paying invoices twice", {"duplicate_payment"}),
    ("segregation of duties and approval limit problems", {"segregation_of_duties", "approval_limit_breach"}),
    ("invoices cut into smaller payments to dodge the limit", {"split_payment"}),
    ("payments right after a vendor changed bank details", {"bank_change_before_payment"}),
    ("approvals that are missing from the system log or came after payment",
     {"approval_log_mismatch", "approval_after_payment"}),
    ("vendors paid into an employee's own bank account", {"employee_vendor_match"}),
]

REPORT_SEEDS = (1, 2, 3, 4, 5)


def pct(x: float) -> str:
    return f"{100 * x:.0f}%"


def spread(values: list[float]) -> dict:
    values = sorted(values)
    if not values:
        return {"n": 0, "p50": None, "p95": None, "mean": None}
    p95 = values[min(len(values) - 1, int(round(0.95 * (len(values) - 1))))]
    return {"n": len(values), "p50": statistics.median(values), "p95": p95, "mean": statistics.fmean(values)}


def ms(x: float | None) -> str:
    return "-" if x is None else f"{x * 1000:.0f} ms"


def load_llm():
    from app.agents.llm import get_llm
    from app.core.config import get_settings

    s = get_settings()
    return get_llm(s.llm_model, s.groq_api_key), s.llm_model


# --- Citation accuracy ---------------------------------------------------------------------------

def true_findings(frames, labels) -> list[dict]:
    truth = set(zip(labels["rule_id"], labels["record_id"]))
    found = [f for f in run_rules(frames) if (f["rule_id"], f["record_id"]) in truth]
    for f in found:
        f["explanation"] = explain(f)
    return found


def citation_eval(findings: list[dict], embedder: Embedder) -> dict:
    policy = load_policy()
    clause_vectors = np.array(embedder.passages([f"{c.title}. {c.text}" for c in policy]))
    clause_vectors /= np.linalg.norm(clause_vectors, axis=1, keepdims=True)

    def global_top(finding):
        q = np.array(embedder.query(query_text(finding)))
        q /= np.linalg.norm(q)
        order = np.argsort(-(clause_vectors @ q))[:CITES]
        return [policy[i].clause for i in order]

    methods: dict[str, list[list[str]]] = {"chroma": [], "fallback": [], "global": []}
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        index = PolicyIndex(tmp)
        ingest_policy(index, "eval", embedder, policy)
        for f in findings:
            methods["chroma"].append([c["clause"] for c in citations_for(f, index, "eval", embedder, policy)])
            methods["fallback"].append([c["clause"] for c in citations_for(f, None, "eval", None, policy)])
            methods["global"].append(global_top(f))

    result: dict = {"findings": len(findings), "by_rule": {}, "overall": {}}
    for name, cited in methods.items():
        hits1 = [c[0] == GOLD[f["rule_id"]] for c, f in zip(cited, findings)]
        hits2 = [GOLD[f["rule_id"]] in c for c, f in zip(cited, findings)]
        # A citation is on-rule when the clause is one the policy ties to the finding's rule.
        on_rule = [all(RULES_OF[x] == () or f["rule_id"] in RULES_OF[x] for x in c) for c, f in zip(cited, findings)]
        result["overall"][name] = {
            "top1": sum(hits1) / len(hits1), "top2": sum(hits2) / len(hits2), "on_rule": sum(on_rule) / len(on_rule),
        }
        for rule in GOLD:
            idx = [i for i, f in enumerate(findings) if f["rule_id"] == rule]
            if idx:
                row = result["by_rule"].setdefault(rule, {"n": len(idx)})
                row[name] = {"top1": sum(hits1[i] for i in idx) / len(idx), "top2": sum(hits2[i] for i in idx) / len(idx)}
    return result


RULES_OF = {c.clause: c.rules for c in load_policy()}


# --- Planner -------------------------------------------------------------------------------------

def planner_eval(llm) -> dict:
    def score(choose):
        tp = fp = fn = exact = 0
        sizes, times = [], []
        for scope, gold in PLANNER_CASES:
            t = time.perf_counter()
            chosen = set(choose(scope))
            times.append(time.perf_counter() - t)
            tp += len(chosen & gold)
            fp += len(chosen - gold)
            fn += len(gold - chosen)
            exact += chosen == gold
            sizes.append(len(chosen))
        return {
            "precision": tp / (tp + fp) if tp + fp else 1.0, "recall": tp / (tp + fn) if tp + fn else 1.0,
            "exact": exact / len(PLANNER_CASES), "mean_checks": statistics.fmean(sizes),
            "latency": spread(times),
        }

    out = {"cases": len(PLANNER_CASES), "no_llm": score(lambda s: plan_audit(None, s or None)[0])}
    if llm is not None:
        out["llm"] = score(lambda s: plan_audit(llm, s or None)[0])
        misses = []
        for scope, gold in PLANNER_CASES:
            chosen = set(plan_audit(llm, scope or None)[0])
            if chosen != gold:
                misses.append({"scope": scope, "chosen": sorted(chosen), "expected": sorted(gold)})
        out["llm_misses"] = misses
    return out


# --- Reporter ------------------------------------------------------------------------------------

_ID = re.compile(r"\b[A-Za-z]{2,6}-?\d{3,}\b")


def scenario(seed: int):
    """A finished audit: a reviewer who decides every high finding against the answer key."""
    data = build(300, seed, negatives=HARD_DEFAULTS)
    truth = set(zip(data.labels["rule_id"], data.labels["record_id"]))
    rows = []
    for f in run_rules(data.frames):
        f["explanation"] = explain(f)
        real = (f["rule_id"], f["record_id"]) in truth
        f["status"] = ("approved" if real else "rejected") if f["requires_review"] else "open"
        rows.append(f)
    records = sum(len(df) for df in data.frames.values())
    order = {"high": 0, "medium": 1, "low": 2}
    top = sorted(rows, key=lambda r: (order[r["severity"]], -float(r["evidence"].get("amount", 0) or 0)))[:8]
    return summarize(rows, records), top


def report_quality(text: str, summary: dict, facts: str) -> dict:
    nums = _numbers(text)
    expected = {summary["records"], summary["flagged"], summary["confirmed"], summary["rejected"]}
    if summary["confirmed"]:
        expected.add(round(summary["value_confirmed"], 2))
    words = len(text.split())
    bullets = sum(1 for line in text.splitlines() if line.lstrip().startswith("- "))
    return {
        "coverage": sum(float(x) in nums for x in expected) / len(expected),
        "invented_numbers": len(nums - _numbers(facts)),
        "invented_ids": len(set(_ID.findall(text)) - set(_ID.findall(facts))),
        "words": words,
        "bullets": bullets,
        "ascii": text.isascii(),
    }


def reporter_eval(llm) -> dict:
    runs = {"template": [], "llm_raw": [], "llm_guarded": []}
    latency, fell_back = [], 0
    for seed in REPORT_SEEDS:
        summary, top = scenario(seed)
        facts = _facts(summary, top)
        runs["template"].append(report_quality(template_report(summary), summary, facts))
        if llm is None:
            continue
        from app.agents.reporter import SYSTEM

        t = time.perf_counter()
        raw = str(llm.invoke([("system", SYSTEM), ("human", facts)]).content).strip()
        latency.append(time.perf_counter() - t)
        runs["llm_raw"].append(report_quality(raw, summary, facts))
        guarded = write_report(llm, summary, top)
        fell_back += guarded == template_report(summary)
        runs["llm_guarded"].append(report_quality(guarded, summary, facts))

    def mean(rows, key):
        return statistics.fmean(float(r[key]) for r in rows)

    out = {"scenarios": len(REPORT_SEEDS), "fell_back": fell_back, "llm_latency": spread(latency)}
    for name, rows in runs.items():
        if not rows:
            continue
        out[name] = {
            "coverage": mean(rows, "coverage"),
            "invented_numbers": sum(r["invented_numbers"] for r in rows),
            "invented_ids": sum(r["invented_ids"] for r in rows),
            "words": mean(rows, "words"),
            "within_130_words": sum(r["words"] <= 130 for r in rows) / len(rows),
            "bullets_4_to_6": sum(4 <= r["bullets"] <= 6 for r in rows) / len(rows),
            "ascii": sum(r["ascii"] for r in rows) / len(rows),
        }
    return out


# --- Stage latency -------------------------------------------------------------------------------

def stage_latency(embedder: Embedder, llm, repeats: int) -> dict:
    policy = load_policy()
    data = build(600, 42, negatives=HARD_DEFAULTS)
    rules_t, cite_t, plan_t, report_t = [], [], [], []
    summary, top = scenario(1)
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        index = PolicyIndex(tmp)
        ingest_policy(index, "eval", embedder, policy)
        sample = true_findings(data.frames, data.labels)
        for f in sample[:2]:
            citations_for(f, index, "eval", embedder, policy)  # warm the model
        for _ in range(repeats):
            t = time.perf_counter()
            found = run_rules(data.frames)
            rules_t.append(time.perf_counter() - t)
        per = []
        for f in sample:
            t = time.perf_counter()
            citations_for(f, index, "eval", embedder, policy)
            per.append(time.perf_counter() - t)
        cite_t = per
        n_findings = len(found)
    if llm is not None:
        for scope, _ in PLANNER_CASES[2:2 + repeats]:
            t = time.perf_counter()
            plan_audit(llm, scope)
            plan_t.append(time.perf_counter() - t)
        for _ in range(repeats):
            t = time.perf_counter()
            write_report(llm, summary, top)
            report_t.append(time.perf_counter() - t)
    return {
        "rows": sum(len(df) for df in data.frames.values()), "findings": n_findings,
        "rules_all": spread(rules_t), "citation_per_finding": spread(cite_t),
        "planner_llm": spread(plan_t), "reporter_llm": spread(report_t),
    }


# --- Real runs (database) ------------------------------------------------------------------------

def database_eval(pos: int, seed: int) -> dict:
    from app.core.config import get_settings
    from app.core.db import make_pool

    pool = make_pool(get_settings().database_url)
    pool.open()
    try:
        with pool.connection() as conn:
            org = conn.execute("select id from organizations order by created_at limit 1").fetchone()
            if org is None:
                return {"error": "no organisation"}
            org_id = org["id"]
            steps = conn.execute(
                "select run_id, agent, action, created_at from agent_steps where org_id = %s order by run_id, id",
                (org_id,)).fetchall()
            runs = conn.execute(
                "select id, created_at, status from audit_runs where org_id = %s and status = 'completed'",
                (org_id,)).fetchall()
            reviewed = conn.execute(
                "select rule_id, record_id, status from findings where org_id = %s "
                "and status in ('approved', 'rejected')", (org_id,)).fetchall()
    finally:
        pool.close()

    by_run: dict = {}
    for s in steps:
        by_run.setdefault(s["run_id"], []).append(s)
    totals, per_agent = [], {}
    for run in runs:
        seq = by_run.get(run["id"], [])
        if len(seq) < 2:
            continue
        prev, active = run["created_at"], 0.0
        for s in seq:
            gap = (s["created_at"] - prev).total_seconds()
            prev = s["created_at"]
            if s["action"] == "Resumed":
                continue  # the gap before Resumed is the human wait
            active += gap
            per_agent.setdefault(s["agent"], []).append(gap)
        totals.append(active)
    out: dict = {
        "completed_runs": len(runs),
        "active_seconds": spread(totals),
        "per_agent_step_seconds": {a: spread(v) for a, v in per_agent.items()},
        "reviewed": len(reviewed),
    }
    if reviewed:
        confirmed = sum(r["status"] == "approved" for r in reviewed)
        out["confirmed_rate"] = confirmed / len(reviewed)
        by_rule: dict = {}
        for r in reviewed:
            row = by_rule.setdefault(r["rule_id"], {"reviewed": 0, "confirmed": 0})
            row["reviewed"] += 1
            row["confirmed"] += r["status"] == "approved"
        out["by_rule"] = by_rule
        data = build(pos, seed, negatives=HARD_DEFAULTS)
        truth = set(zip(data.labels["rule_id"], data.labels["record_id"]))
        known = {(r["rule_id"], r["record_id"]) for r in run_rules(data.frames)}
        matched = [r for r in reviewed if (r["rule_id"], r["record_id"]) in known]
        if matched:
            agree = sum((r["status"] == "approved") == ((r["rule_id"], r["record_id"]) in truth) for r in matched)
            out["agreement_with_answer_key"] = {"matched": len(matched), "agree": agree, "rate": agree / len(matched)}
    return out


# --- Printing ------------------------------------------------------------------------------------

def print_citations(c: dict) -> None:
    print(f"\nCITATION ACCURACY ({c['findings']} true findings; gold = one clause per rule)")
    print(f"{'method':<34}{'top-1':>8}{'top-2':>8}{'on-rule':>9}")
    labels = {"chroma": "rule-scoped, embedding (shipped)", "fallback": "first declared clauses (no model)",
              "global": "embedding, no rule filter"}
    for name, m in c["overall"].items():
        print(f"{labels[name]:<34}{pct(m['top1']):>8}{pct(m['top2']):>8}{pct(m['on_rule']):>9}")
    print(f"\n{'rule':<24}{'n':>4}{'gold':>6}{'chroma top-1/2':>16}{'fallback top-1/2':>18}{'global top-1/2':>16}")
    for rule, row in c["by_rule"].items():
        cells = [f"{pct(row[k]['top1'])}/{pct(row[k]['top2'])}" for k in ("chroma", "fallback", "global")]
        print(f"{rule:<24}{row['n']:>4}{GOLD[rule]:>6}{cells[0]:>16}{cells[1]:>18}{cells[2]:>16}")


def print_planner(p: dict) -> None:
    print(f"\nPLANNER ({p['cases']} scopes)")
    print(f"{'':<10}{'precision':>10}{'recall':>8}{'exact':>7}{'checks':>8}{'latency p50':>13}")
    for name in ("no_llm", "llm"):
        if name in p:
            m = p[name]
            print(f"{name:<10}{m['precision']:>10.2f}{m['recall']:>8.2f}{pct(m['exact']):>7}"
                  f"{m['mean_checks']:>8.1f}{ms(m['latency']['p50']):>13}")
    if "llm" not in p:
        print("llm: not measured (no LLM configured)")
    for miss in p.get("llm_misses", []):
        print(f"  miss: {miss['scope']!r} chose {miss['chosen']} expected {miss['expected']}")


def print_reporter(r: dict) -> None:
    print(f"\nREPORTER ({r['scenarios']} finished audits, reviewer = answer key)")
    print(f"{'':<14}{'coverage':>9}{'bad nums':>9}{'bad ids':>8}{'words':>7}{'<=130w':>8}{'4-6 bul':>9}{'ascii':>7}")
    for name in ("template", "llm_raw", "llm_guarded"):
        if name in r:
            m = r[name]
            print(f"{name:<14}{pct(m['coverage']):>9}{m['invented_numbers']:>9}{m['invented_ids']:>8}"
                  f"{m['words']:>7.0f}{pct(m['within_130_words']):>8}{pct(m['bullets_4_to_6']):>9}{pct(m['ascii']):>7}")
    if "llm_raw" in r:
        print(f"guard fell back to the template in {r['fell_back']} of {r['scenarios']} audits; "
              f"LLM latency p50 {ms(r['llm_latency']['p50'])}")
    else:
        print("llm: not measured (no LLM configured)")


def print_latency(l: dict) -> None:
    print(f"\nLATENCY ({l['rows']:,} rows, {l['findings']} findings)")
    for name, label in (("rules_all", f"all {len(RULES)} rules"), ("citation_per_finding", "citation, per finding"),
                        ("planner_llm", "planner LLM call"), ("reporter_llm", "reporter LLM call")):
        m = l[name]
        print(f"{label:<24}n={m['n']:<4}p50 {ms(m['p50']):>9}  p95 {ms(m['p95']):>9}")


def print_database(d: dict) -> None:
    print("\nREAL RUNS (database)")
    if "error" in d:
        print(d["error"])
        return
    a = d["active_seconds"]
    print(f"completed runs: {d['completed_runs']}  active time p50 "
          f"{'-' if a['p50'] is None else f'{a['p50']:.1f} s'} (human wait excluded)")
    for agent, m in d["per_agent_step_seconds"].items():
        print(f"  {agent:<12}steps n={m['n']:<4}p50 {m['p50']:.2f} s")
    print(f"reviewed findings: {d['reviewed']}")
    if d["reviewed"]:
        print(f"confirmed rate (reviewer agrees the rule was right): {pct(d['confirmed_rate'])}")
        for rule, row in d["by_rule"].items():
            print(f"  {rule:<24}{row['confirmed']}/{row['reviewed']} confirmed")
        k = d.get("agreement_with_answer_key")
        print("agreement with answer key: " + (f"{k['agree']}/{k['matched']} = {pct(k['rate'])}" if k
              else "not measured (reviewed record ids do not match the --pos/--seed dataset)"))
    else:
        print("agreement: not measured (no reviewed findings yet)")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--pos", type=int, default=600, help="dataset size, also used to match real runs")
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--repeats", type=int, default=5, help="timing repeats")
    parser.add_argument("--db", action="store_true", help="also read real runs and reviews from the database")
    parser.add_argument("--no-llm", action="store_true")
    parser.add_argument("--json", help="write all results to this file")
    args = parser.parse_args()

    llm, model = (None, None) if args.no_llm else load_llm()
    embedder = Embedder()
    data = build(args.pos, args.seed, negatives=HARD_DEFAULTS)
    results: dict = {"model": model, "pos": args.pos, "seed": args.seed}

    results["citations"] = citation_eval(true_findings(data.frames, data.labels), embedder)
    results["planner"] = planner_eval(llm)
    results["reporter"] = reporter_eval(llm)
    results["latency"] = stage_latency(embedder, llm, args.repeats)
    print(f"model: {model or 'none (deterministic fallbacks only)'}")
    print_citations(results["citations"])
    print_planner(results["planner"])
    print_reporter(results["reporter"])
    print_latency(results["latency"])
    if args.db:
        results["database"] = database_eval(args.pos, args.seed)
        print_database(results["database"])
    if args.json:
        Path(args.json).write_text(json.dumps(results, indent=2, default=str), encoding="utf-8")
        print(f"\nwrote {args.json}")


if __name__ == "__main__":
    main()
