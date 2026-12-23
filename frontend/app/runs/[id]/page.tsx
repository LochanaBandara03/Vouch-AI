"use client";

import Link from "next/link";
import { useParams } from "next/navigation";
import { useCallback, useEffect, useState } from "react";
import AgentPipeline from "@/components/AgentPipeline";
import { SeverityBadge, StatusBadge } from "@/components/Badges";
import PolicyRefs from "@/components/PolicyRefs";
import ReportText from "@/components/ReportText";
import Shell, { useMe } from "@/components/Shell";
import { api, Finding, Run } from "@/lib/api";
import { supabase } from "@/lib/supabase";

// Realtime can miss an update, so the page polls while the agents are working.
const POLL_MS = 3000;

function RunDetail() {
  const { id } = useParams<{ id: string }>();
  const me = useMe();
  const [run, setRun] = useState<Run | null>(null);
  const [findings, setFindings] = useState<Finding[]>([]);
  const [suppressed, setSuppressed] = useState<Finding[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [refreshError, setRefreshError] = useState<string | null>(null);

  const [nudging, setNudging] = useState(false);
  const [nudgeMsg, setNudgeMsg] = useState<{ text: string; ok: boolean } | null>(null);
  const nudge = async () => {
    setNudging(true);
    setNudgeMsg(null);
    try {
      const r = await api.nudgeReviewers(id);
      setNudgeMsg(r.notified === 0
        ? { text: "There is no other active reviewer to notify.", ok: false }
        : { text: `Reminder sent to ${r.notified} reviewer${r.notified === 1 ? "" : "s"}.`, ok: true });
    } catch (e) {
      setNudgeMsg({ text: (e as Error).message, ok: false });
    } finally {
      setNudging(false);
    }
  };

  const load = useCallback(async () => {
    const [r, f, s] = await Promise.all([
      api.run(id),
      api.findings(id),
      api.findings(id, "suppressed").catch(() => [] as Finding[]),
    ]);
    // The default list may or may not include suppressed findings; keep them apart either way.
    const seen = new Set<string>();
    const suppressedAll = [...f, ...s].filter((x) => {
      if (x.status !== "suppressed" || seen.has(x.id)) return false;
      seen.add(x.id);
      return true;
    });
    setRun(r);
    setFindings(f.filter((x) => x.status !== "suppressed"));
    setSuppressed(suppressedAll);
  }, [id]);

  useEffect(() => {
    const refresh = () =>
      load().then(() => setRefreshError(null)).catch((e) => setRefreshError((e as Error).message));
    load().catch((e) => setError(e.message));
    const channel = supabase
      .channel(`run-${id}`)
      .on("postgres_changes", { event: "INSERT", schema: "public", table: "agent_steps", filter: `run_id=eq.${id}` }, refresh)
      .on("postgres_changes", { event: "UPDATE", schema: "public", table: "audit_runs", filter: `id=eq.${id}` }, refresh)
      .subscribe();
    return () => { supabase.removeChannel(channel); };
  }, [id, load]);

  const active = run?.active;
  useEffect(() => {
    if (!active) return;
    const timer = setInterval(() => { load().catch(() => {}); }, POLL_MS);
    return () => clearInterval(timer);
  }, [active, load]);

  const backLink = (
    <Link href="/audits" className="text-sm text-muted underline underline-offset-2 hover:text-ink">
      &larr; Back to audits
    </Link>
  );
  if (error)
    return (
      <div className="space-y-4">
        {backLink}
        <p role="alert" className="rounded-xl border border-red-200 bg-red-50 p-3 text-sm text-red-900">{error}</p>
      </div>
    );
  if (!run) return <p className="text-muted">Loading…</p>;
  const canReview = me.role === "admin" || me.role === "reviewer";
  const canNudge = (me.role === "admin" || me.role === "auditor") && run.status === "awaiting_review";

  return (
    <div className="space-y-6">
      {backLink}
      <div className="flex flex-wrap items-center gap-3">
        <h1 className="text-lg font-semibold">{run.scope ?? "Full audit"}</h1>
        <StatusBadge status={run.status} />
        {canNudge && (
          <button
            onClick={nudge}
            disabled={nudging}
            className="ml-auto rounded-full border border-ink/15 px-4 py-1.5 text-sm hover:bg-paper disabled:opacity-50"
          >
            {nudging ? "Sending…" : "Nudge reviewers"}
          </button>
        )}
      </div>
      {nudgeMsg && (nudgeMsg.ok ? (
        <p role="status" className="rounded-xl bg-sage-soft p-3 text-sm text-ink">{nudgeMsg.text}</p>
      ) : (
        <p role="alert" className="rounded-xl border border-red-200 bg-red-50 p-3 text-sm text-red-900">{nudgeMsg.text}</p>
      ))}
      {refreshError && (
        <p role="alert" className="rounded-xl border border-red-200 bg-red-50 p-3 text-sm text-red-900">
          Could not refresh this run: {refreshError}
        </p>
      )}
      {run.status === "completed" && (
        <p className="rounded-xl bg-sage-soft p-3 text-sm text-ink">
          Audit complete.{" "}
          <Link href="/audits" className="font-medium underline underline-offset-2">View the dashboard</Link>
        </p>
      )}
      {run.error && <p className="rounded-xl border border-red-200 bg-red-50 p-3 text-sm text-red-900">{run.error}</p>}

      <AgentPipeline run={run} findings={findings} canReview={canReview} />

      <details className="rounded-[2rem] border border-ink/15 bg-paper p-5 text-sm">
        <summary className="cursor-pointer font-medium">Full trace ({run.steps?.length ?? 0} steps)</summary>
        <ol className="mt-3 space-y-1">
          {run.steps?.map((s) => (
            <li key={s.id} className="flex flex-wrap gap-x-3">
              <span className="w-20 shrink-0 tabular-nums text-muted">{new Date(s.created_at).toLocaleTimeString()}</span>
              <span className="font-medium">{s.agent}</span>
              <span>{s.action}</span>
              {s.detail != null && <span className="min-w-0 break-all text-muted">{JSON.stringify(s.detail)}</span>}
            </li>
          ))}
        </ol>
      </details>

      {run.report && (
        <section>
          <h2 className="mb-2 font-semibold">Report</h2>
          <div className="rounded-[2rem] border border-ink/15 bg-paper p-6">
            <ReportText text={run.report} />
          </div>
        </section>
      )}

      <section>
        <h2 className="mb-2 font-semibold">Findings ({findings.length})</h2>
        <div className="divide-y overflow-hidden rounded-[2rem] border border-ink/15 bg-paper">
          {findings.map((f) => (
            <details key={f.id} className="p-4 text-sm">
              <summary className="flex cursor-pointer flex-wrap items-center gap-3">
                <SeverityBadge severity={f.severity} />
                <span className="font-medium">{f.rule_id}</span>
                <span className="text-muted">{f.record_id}</span>
                <span className="ml-auto"><StatusBadge status={f.status} /></span>
              </summary>
              <p className="mt-2">{f.explanation}</p>
              <div className="mt-2"><PolicyRefs refs={f.policy_refs} /></div>
              {!!f.risk_reasons?.length && (
                <div className="mt-2">
                  <p className="text-xs font-medium text-muted">Why this rank</p>
                  <ul className="list-disc pl-5">
                    {f.risk_reasons.map((r, i) => <li key={i}>{r}</li>)}
                  </ul>
                </div>
              )}
              {f.review_note &&<p className="mt-1 text-muted">Reviewer: {f.review_note}</p>}
              <pre className="mt-2 overflow-x-auto rounded-xl bg-mist p-2 text-xs">{JSON.stringify(f.evidence, null, 2)}</pre>
            </details>
          ))}
        </div>
      </section>

      {suppressed.length > 0 && (
        <details className="rounded-[2rem] border border-ink/15 bg-paper">
          <summary className="cursor-pointer p-5 font-semibold">Suppressed findings ({suppressed.length})</summary>
          <div className="space-y-2 px-5 pb-5">
            <p className="text-sm text-muted">
              A reviewer suppressed similar findings, so these were not queued for review. They are still saved and
              counted in the report, separately from open and confirmed findings.
            </p>
            <div className="divide-y overflow-hidden rounded-xl border border-ink/15">
              {suppressed.map((f) => (
                <details key={f.id} className="p-4 text-sm">
                  <summary className="flex cursor-pointer flex-wrap items-center gap-3">
                    <SeverityBadge severity={f.severity} />
                    <span className="font-medium">{f.rule_id}</span>
                    <span className="text-muted">{f.record_id}</span>
                    <span className="ml-auto"><StatusBadge status={f.status} /></span>
                  </summary>
                  <p className="mt-2">{f.explanation}</p>
                  <div className="mt-2"><PolicyRefs refs={f.policy_refs} /></div>
                  {f.review_note && <p className="mt-1 text-muted">Reviewer: {f.review_note}</p>}
                  <pre className="mt-2 overflow-x-auto rounded-xl bg-mist p-2 text-xs">{JSON.stringify(f.evidence, null, 2)}</pre>
                </details>
              ))}
            </div>
          </div>
        </details>
      )}
    </div>
  );
}

export default function Page() {
  return <Shell><RunDetail /></Shell>;
}
