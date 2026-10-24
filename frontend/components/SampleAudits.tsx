import { SeverityBadge, StatusBadge } from "@/components/Badges";
import { KpiGrid, SampleNotice } from "@/components/SampleNotice";
import { AUDIT_KPIS, FINDINGS_BY_RULE, SAMPLE_RUNS } from "@/lib/sample";

export default function SampleAudits() {
  const max = Math.max(...FINDINGS_BY_RULE.map((r) => r.count), 1);

  return (
    <div className="space-y-6">
      <SampleNotice />

      <div className="flex flex-wrap items-center justify-between gap-3">
        <h1 className="text-4xl">Audits</h1>
        <button type="button" disabled title="Preview only" aria-label="Start audit (preview only)"
          className="rounded-full bg-ink px-5 py-2 text-sm text-mist disabled:opacity-40">
          Start audit
        </button>
      </div>

      <KpiGrid items={AUDIT_KPIS} label="Audit key figures" />

      <section aria-labelledby="by-rule" className="rounded-[2rem] border border-ink/15 bg-paper p-5">
        <h2 id="by-rule" className="mb-4 text-2xl">Findings by rule</h2>
        <ul className="space-y-3">
          {FINDINGS_BY_RULE.map((r) => (
            <li key={r.rule_id} className="grid grid-cols-1 items-center gap-1 text-sm sm:grid-cols-[13rem_1fr_auto] sm:gap-4">
              <span className="truncate font-medium">{r.rule_id}</span>
              <div className="h-3 overflow-hidden rounded-full bg-sage-soft"
                role="img" aria-label={`${r.rule_id}: ${r.count} findings`}>
                <div className="h-full rounded-full bg-ink" style={{ width: `${(r.count / max) * 100}%` }} />
              </div>
              <span className="flex items-center gap-2">
                <span className="w-6 text-right tabular-nums">{r.count}</span>
                <SeverityBadge severity={r.severity} />
              </span>
            </li>
          ))}
        </ul>
      </section>

      <section aria-labelledby="recent-runs" className="rounded-[2rem] border border-ink/15 bg-paper p-5">
        <h2 id="recent-runs" className="mb-3 text-2xl">Recent runs</h2>
        <div className="overflow-x-auto">
          <table className="w-full min-w-[36rem] text-left text-sm">
            <thead className="text-muted">
              <tr>
                <th scope="col" className="py-2 pr-4 font-medium">Run</th>
                <th scope="col" className="py-2 pr-4 font-medium">Dataset</th>
                <th scope="col" className="py-2 pr-4 font-medium">Status</th>
                <th scope="col" className="py-2 pr-4 text-right font-medium">Findings</th>
                <th scope="col" className="py-2 font-medium">Started</th>
              </tr>
            </thead>
            <tbody className="divide-y">
              {SAMPLE_RUNS.map((r) => (
                <tr key={r.id}>
                  <td className="py-2.5 pr-4 font-medium">{r.name}</td>
                  <td className="py-2.5 pr-4 text-muted">{r.dataset}</td>
                  <td className="py-2.5 pr-4"><StatusBadge status={r.status} /></td>
                  <td className="py-2.5 pr-4 text-right tabular-nums">{r.findings}</td>
                  <td className="py-2.5 whitespace-nowrap text-muted">{r.started}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>
    </div>
  );
}
