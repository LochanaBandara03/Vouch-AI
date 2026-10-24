"use client";

import { useParams } from "next/navigation";
import { useCallback, useEffect, useState } from "react";
import { SeverityBadge, StatusBadge } from "@/components/Badges";
import Shell from "@/components/Shell";
import { api, Finding, Run } from "@/lib/api";
import { supabase } from "@/lib/supabase";

function RunDetail() {
  const { id } = useParams<{ id: string }>();
  const [run, setRun] = useState<Run | null>(null);
  const [findings, setFindings] = useState<Finding[]>([]);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    const [r, f] = await Promise.all([api.run(id), api.findings(id)]);
    setRun(r);
    setFindings(f);
  }, [id]);

  useEffect(() => {
    load().catch((e) => setError(e.message));
    const channel = supabase
      .channel(`run-${id}`)
      .on("postgres_changes", { event: "INSERT", schema: "public", table: "agent_steps", filter: `run_id=eq.${id}` }, () => load())
      .on("postgres_changes", { event: "UPDATE", schema: "public", table: "audit_runs", filter: `id=eq.${id}` }, () => load())
      .subscribe();
    return () => { supabase.removeChannel(channel); };
  }, [id, load]);

  if (error) return <p className="text-red-700">{error}</p>;
  if (!run) return <p className="text-slate-500">Loading…</p>;

  return (
    <div className="space-y-6">
      <div className="flex items-center gap-3">
        <h1 className="text-lg font-semibold">{run.scope ?? "Full audit"}</h1>
        <StatusBadge status={run.status} />
      </div>
      {run.error && <p className="rounded bg-red-50 p-3 text-sm text-red-700">{run.error}</p>}
      {run.plan && <p className="text-sm text-slate-600">Plan: {run.plan.reason}</p>}

      <section>
        <h2 className="mb-2 font-semibold">Agent steps</h2>
        <ol className="space-y-1 rounded-lg border bg-white p-4 text-sm">
          {run.steps?.map((s) => (
            <li key={s.id}><span className="font-medium">{s.agent}</span> · {s.action}</li>
          ))}
        </ol>
      </section>

      {run.report && (
        <section>
          <h2 className="mb-2 font-semibold">Report</h2>
          <pre className="whitespace-pre-wrap rounded-lg border bg-white p-4 text-sm">{run.report}</pre>
        </section>
      )}

      <section>
        <h2 className="mb-2 font-semibold">Findings ({findings.length})</h2>
        <div className="divide-y rounded-lg border bg-white">
          {findings.map((f) => (
            <details key={f.id} className="p-4 text-sm">
              <summary className="flex cursor-pointer items-center gap-3">
                <SeverityBadge severity={f.severity} />
                <span className="font-medium">{f.rule_id}</span>
                <span className="text-slate-500">{f.record_id}</span>
                <span className="ml-auto"><StatusBadge status={f.status} /></span>
              </summary>
              <p className="mt-2">{f.explanation}</p>
              {f.review_note && <p className="mt-1 text-slate-500">Reviewer: {f.review_note}</p>}
              <pre className="mt-2 overflow-x-auto rounded bg-slate-50 p-2 text-xs">{JSON.stringify(f.evidence, null, 2)}</pre>
            </details>
          ))}
        </div>
      </section>
    </div>
  );
}

export default function Page() {
  return <Shell><RunDetail /></Shell>;
}
