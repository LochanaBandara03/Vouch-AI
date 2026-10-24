"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import type { Finding, Run } from "@/lib/api";

type State = "waiting" | "active" | "done" | "paused" | "failed" | "skipped";
type Detail = Record<string, unknown>;

const AGENTS = ["planner", "detector", "compliance", "review_gate", "reporter"] as const;
type Agent = (typeof AGENTS)[number];

const TITLES: Record<Agent, string> = {
  planner: "Planner", detector: "Detector", compliance: "Compliance", review_gate: "Human review", reporter: "Reporter",
};
const POS = Object.fromEntries(AGENTS.map((a, i) => [a, i])) as Record<Agent, number>;
const STAGE: Record<string, number> = {
  queued: POS.planner, planning: POS.planner, detecting: POS.detector,
  awaiting_review: POS.review_gate, resuming: POS.review_gate, reporting: POS.reporter,
  completed: AGENTS.length,
};

// Mirrors the rule catalogue in backend/app/rules/financial.py. Unknown rules fall back to their id.
const RULES: Record<string, { label: string; does: string }> = {
  duplicate_payment: { label: "Duplicate payments", does: "same vendor and amount paid within 7 days" },
  segregation_of_duties: { label: "Segregation of duties", does: "created and approved by the same person" },
  approval_limit_breach: { label: "Approval limits", does: "amount above the approver's limit" },
  ghost_vendor: { label: "Ghost vendors", does: "paid a vendor with no purchase orders" },
  invoice_po_mismatch: { label: "Invoice vs PO", does: "invoice differs from its PO by more than 5%" },
  unrecorded_payment: { label: "Unrecorded payments", does: "payment with no journal entry" },
  off_hours_posting: { label: "Off-hours postings", does: "journal posted at a weekend or overnight" },
};

const asDetail = (d: unknown): Detail => (d && typeof d === "object" ? (d as Detail) : {});
const num = (v: unknown) => (typeof v === "number" ? v : 0);

function stateOf(agent: Agent, run: Run, hadReview: boolean, cited: boolean, detected: boolean): State {
  const idx = AGENTS.indexOf(agent);
  if (run.status === "failed") {
    const at = Math.max(AGENTS.indexOf((run.current_step ?? "planner") as Agent), 0);
    if (agent === "review_gate" && !hadReview) return idx < at ? "skipped" : "waiting";
    return idx < at ? "done" : idx === at ? "failed" : "waiting";
  }
  const cur = STAGE[run.status] ?? 0;
  if (agent === "compliance") {
    if (cited) return "done";
    if (run.status === "detecting") return detected ? "active" : "waiting";
    if (cur > POS.compliance) return "skipped";
    return "waiting";
  }
  if (agent === "review_gate") {
    if (run.status === "awaiting_review") return "paused";
    if (run.status === "resuming") return "active";
    if (!hadReview) return cur > POS.review_gate ? "skipped" : "waiting";
    return cur > POS.review_gate ? "done" : "waiting";
  }
  return idx < cur ? "done" : idx === cur ? "active" : "waiting";
}

function useNow(running: boolean) {
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    if (!running) return;
    const t = setInterval(() => setNow(Date.now()), 1000);
    return () => clearInterval(t);
  }, [running]);
  return now;
}

function Icon({ state }: { state: State }) {
  const base = "relative flex h-9 w-9 shrink-0 items-center justify-center rounded-full";
  if (state === "active")
    return (
      <span className={`${base} bg-lime`} aria-hidden>
        <span className="agent-ping absolute inset-0 rounded-full bg-lime" />
        <span className="relative h-4 w-4 animate-spin rounded-full border-2 border-ink border-t-transparent motion-reduce:animate-none" />
      </span>
    );
  const glyph: Record<Exclude<State, "active">, { cls: string; d: string }> = {
    done: { cls: "bg-ink text-mist", d: "M5 12.5l4.5 4.5L19 7.5" },
    paused: { cls: "bg-lime text-ink", d: "M9 6v12M15 6v12" },
    failed: { cls: "bg-red-100 text-red-900", d: "M7 7l10 10M17 7L7 17" },
    skipped: { cls: "border border-ink/25 bg-paper text-muted", d: "M7 12h10" },
    waiting: { cls: "border-2 border-sage bg-paper text-transparent", d: "M12 12h0" },
  };
  const g = glyph[state];
  return (
    <span className={`${base} ${g.cls}`} aria-hidden>
      <svg viewBox="0 0 24 24" className="h-5 w-5" fill="none" stroke="currentColor" strokeWidth="2.5" strokeLinecap="round" strokeLinejoin="round">
        <path d={g.d} />
      </svg>
    </span>
  );
}

function Dots() {
  return (
    <span className="agent-dots ml-1 inline-flex gap-0.5" aria-hidden>
      <span className="h-1 w-1 rounded-full bg-ink" /><span className="h-1 w-1 rounded-full bg-ink" /><span className="h-1 w-1 rounded-full bg-ink" />
    </span>
  );
}

function RuleList({ checks, count, running }: { checks: string[]; count: (r: string) => number | undefined; running: boolean }) {
  const next = running ? checks.find((r) => count(r) === undefined) : undefined;
  const finished = checks.filter((r) => count(r) !== undefined).length;
  return (
    <div className="mt-3 space-y-2">
      <div className="flex items-center justify-between text-xs text-muted">
        <span>{finished} of {checks.length} checks complete</span>
      </div>
      <div className="relative h-1.5 overflow-hidden rounded-full bg-sage-soft" role="progressbar"
        aria-valuemin={0} aria-valuemax={checks.length} aria-valuenow={finished} aria-label="Checks complete">
        <div className="h-full rounded-full bg-ink transition-[width] duration-500" style={{ width: `${(finished / Math.max(checks.length, 1)) * 100}%` }} />
        {running && <div className="agent-sweep absolute inset-y-0 left-0 w-1/4 rounded-full bg-lime/80" />}
      </div>
      <ul className="space-y-1.5 pt-1 text-sm">
        {checks.map((r) => {
          const c = count(r);
          const info = RULES[r];
          return (
            <li key={r} className={`flex items-center gap-3 ${c !== undefined ? "agent-in" : ""}`}>
              <span className="flex h-5 w-5 shrink-0 items-center justify-center" aria-hidden>
                {c !== undefined ? (
                  <svg viewBox="0 0 24 24" className="h-4 w-4 text-ink" fill="none" stroke="currentColor" strokeWidth="3" strokeLinecap="round" strokeLinejoin="round"><path d="M5 12.5l4.5 4.5L19 7.5" /></svg>
                ) : r === next ? (
                  <span className="h-3.5 w-3.5 animate-spin rounded-full border-2 border-ink border-t-transparent motion-reduce:animate-none" />
                ) : (
                  <span className="h-2 w-2 rounded-full bg-sage" />
                )}
              </span>
              <span className={c === undefined && r !== next ? "text-muted" : "text-ink"}>
                <span className="font-medium">{info?.label ?? r}</span>
                {info && <span className="text-muted"> · {info.does}</span>}
              </span>
              <span className="ml-auto tabular-nums text-muted">
                {c !== undefined ? <><span className="text-ink">{c}</span> found</> : r === next ? "checking" : ""}
              </span>
            </li>
          );
        })}
      </ul>
    </div>
  );
}

export default function AgentPipeline({ run, findings, canReview }: { run: Run; findings: Finding[]; canReview: boolean }) {
  const steps = run.steps ?? [];
  const hadReview = steps.some((s) => s.agent === "review_gate" && s.action === "Paused")
    || run.status === "awaiting_review" || run.status === "resuming";
  const cite = steps.find((s) => s.agent === "compliance" && s.action === "cite");
  const detected = steps.some((s) => s.agent === "detector" && s.action === "detect");
  const states = Object.fromEntries(
    AGENTS.map((a) => [a, stateOf(a, run, hadReview, Boolean(cite), detected)]),
  ) as Record<Agent, State>;
  const activeAgent = AGENTS.find((a) => states[a] === "active");
  const now = useNow(Boolean(activeAgent));

  // An agent has been working since the previous agent's last step.
  const since = (() => {
    if (!activeAgent) return null;
    const prior = [...steps].reverse().find((s) => s.agent !== activeAgent);
    return new Date(prior?.created_at ?? run.created_at).getTime();
  })();
  const seconds = since === null ? 0 : Math.max(0, Math.round((now - since) / 1000));

  const ruleSteps = steps.filter((s) => s.agent === "detector" && s.action === "rule").map((s) => asDetail(s.detail));
  const found = new Map(ruleSteps.map((d) => [String(d.rule_id), num(d.findings)]));
  const checks = run.plan?.checks ?? [...found.keys()];
  const loadRows = asDetail(steps.find((s) => s.agent === "detector" && s.action === "load")?.detail).rows as Record<string, number> | undefined;
  const totalRows = loadRows ? Object.values(loadRows).reduce((a, b) => a + b, 0) : 0;
  const detect = asDetail(steps.find((s) => s.agent === "detector" && s.action === "detect")?.detail);
  const detectorDone = states.detector === "done" || states.detector === "failed";
  const count = (r: string) => found.get(r) ?? (states.detector === "done" ? findings.filter((f) => f.rule_id === r).length : undefined);
  const usedModel = asDetail(steps.find((s) => s.agent === "reporter" && s.action === "summarise")?.detail).model !== false;

  const pending = findings.filter((f) => f.status === "pending_review").length;
  const approved = findings.filter((f) => f.status === "approved").length;
  const rejected = findings.filter((f) => f.status === "rejected").length;

  const citeDetail = asDetail(cite?.detail);
  const body: Record<Agent, { headline: string; text: React.ReactNode; extra?: React.ReactNode }> = {
    compliance: states.compliance === "done"
      ? {
          headline: `${num(citeDetail.cited)} of ${num(citeDetail.findings)} findings cite a policy clause`,
          text: "Each citation is saved on its finding, so reviewers can see which policy clause it breaks.",
        }
      : states.compliance === "active"
        ? {
            headline: "Matching findings to policy clauses",
            text: "Each finding is compared with the clauses for its rule. Clauses are ranked by a local embedding model; without the index, the rule's first clauses are cited.",
          }
        : states.compliance === "skipped"
          ? { headline: "Not run", text: "This audit ran before the compliance step existed." }
          : { headline: "Waiting", text: "Runs after the detector has produced its findings." },
    planner: states.planner === "done" || (run.plan && states.planner !== "active")
      ? {
          headline: `Chose ${checks.length} check${checks.length === 1 ? "" : "s"} to run`,
          text: run.plan?.reason ?? "Plan saved.",
        }
      : {
          headline: "Choosing which checks to run",
          text: "Reading the audit scope and picking from the deterministic rule catalogue. A language model may help decide; if it cannot, every rule runs.",
        },
    detector: states.detector === "done"
      ? {
          headline: `${num(detect.findings) || findings.length} findings, ${num(detect.review_required) || pending + approved + rejected} high-risk`,
          text: "Every finding comes from a deterministic rule and carries its evidence. The language model never creates a finding.",
        }
      : {
          headline: "Scanning the ledger",
          text: totalRows
            ? `Loaded ${totalRows.toLocaleString()} rows from ${Object.keys(loadRows ?? {}).length} tables. Running each rule against them.`
            : "Loading the dataset from the database.",
        },
    review_gate: states.review_gate === "paused"
      ? {
          headline: `Paused: ${pending} high-risk finding${pending === 1 ? "" : "s"} need a human decision`,
          text: "Nothing is running. The audit is saved and resumes by itself the moment the last finding is approved or rejected.",
          extra: canReview && (
            <Link href="/review" className="mt-3 inline-block rounded-full bg-ink px-4 py-1.5 text-sm text-mist hover:bg-ink/85">
              Open the review queue
            </Link>
          ),
        }
      : states.review_gate === "done"
        ? { headline: "Reviewed by a person", text: `${approved} confirmed, ${rejected} rejected as false positives.` }
        : states.review_gate === "active"
          ? { headline: "Review finished, resuming", text: "Picking the audit back up from its saved state." }
          : states.review_gate === "skipped"
            ? { headline: "Skipped", text: "No high-risk findings, so no human review was needed." }
            : { headline: "Waiting", text: "Only used when the detector finds high-risk findings." },
    reporter: states.reporter === "done"
      ? { headline: "Report written", text: "The executive summary is below." }
      : states.reporter === "active"
        ? {
            headline: "Writing the executive summary",
            text: usedModel
              ? "Turning the confirmed counts and top findings into a short report. The model only sees those facts and cannot add findings."
              : "Building the report from a template, because no language model is configured.",
          }
        : { headline: "Waiting", text: "Writes the report once the findings are settled." },
  };

  const failedText = run.error ?? "This step failed.";

  return (
    <section aria-labelledby="pipeline">
      <h2 id="pipeline" className="mb-3 text-2xl">Agents at work</h2>
      <p className="sr-only" aria-live="polite">
        {activeAgent ? `${TITLES[activeAgent]}: ${body[activeAgent].headline}` : `Run ${run.status.replace(/_/g, " ")}`}
      </p>
      <ol aria-label="Audit progress" className="space-y-0">
        {AGENTS.map((a, i) => {
          const s = states[a];
          const b = body[a];
          const last = i === AGENTS.length - 1;
          const dim = s === "waiting" || s === "skipped";
          return (
            <li key={a} aria-current={s === "active" ? "step" : undefined} className="flex gap-4">
              <div className="flex flex-col items-center">
                <Icon state={s} />
                {!last && (
                  <span aria-hidden
                    className={`my-1 w-0.5 flex-1 ${s === "done" ? "bg-ink" : states[AGENTS[i + 1]] === "active" || s === "active" ? "agent-flow agent-flow-active" : "bg-sage"}`} />
                )}
              </div>
              <div className={`relative mb-4 min-w-0 flex-1 overflow-hidden rounded-[2rem] border bg-paper p-5 transition-colors ${
                s === "active" ? "border-ink/40 shadow-sm" : s === "paused" ? "border-lime" : s === "failed" ? "border-red-200" : "border-ink/15"
              } ${dim ? "opacity-70" : ""}`}>
                {s === "active" && <div className="agent-sweep absolute inset-x-0 top-0 h-0.5 w-1/4 bg-lime" aria-hidden />}
                <div className="flex flex-wrap items-baseline gap-x-3 gap-y-1">
                  <h3 className="text-xl">{TITLES[a]}</h3>
                  <span className="text-sm text-muted">
                    {s === "active" ? <>working<Dots /> {seconds}s</> : s === "paused" ? "paused" : s === "failed" ? "failed" : s === "done" ? "done" : s === "skipped" ? "skipped" : "waiting"}
                  </span>
                </div>
                <p className={`mt-1 text-sm font-medium ${s === "failed" ? "text-red-900" : "text-ink"}`}>
                  {s === "failed" ? "Stopped with an error" : b.headline}
                </p>
                <p className={`mt-0.5 text-sm ${s === "failed" ? "text-red-900" : "text-muted"}`}>
                  {s === "failed" ? failedText : b.text}
                </p>
                {a === "detector" && checks.length > 0 && s !== "waiting" && (
                  <RuleList checks={checks} count={count} running={s === "active" && !detectorDone} />
                )}
                {a === "planner" && checks.length > 0 && s === "done" && (
                  <ul className="mt-3 flex flex-wrap gap-1.5" aria-label="Selected checks">
                    {checks.map((c) => (
                      <li key={c} className="rounded-full bg-sage-soft px-2.5 py-0.5 text-xs text-ink">{RULES[c]?.label ?? c}</li>
                    ))}
                  </ul>
                )}
                {b.extra}
              </div>
            </li>
          );
        })}
      </ol>
    </section>
  );
}
