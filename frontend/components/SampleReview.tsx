import { SeverityBadge } from "@/components/Badges";
import { KpiGrid } from "@/components/KpiGrid";
import { SampleNotice } from "@/components/SampleNotice";
import { REVIEW_KPIS, REVIEW_QUEUE } from "@/lib/sample";

export default function SampleReview() {
  return (
    <div className="space-y-6">
      <SampleNotice />
      <h1 className="text-4xl">Review queue</h1>

      <KpiGrid items={REVIEW_KPIS} label="Review summary" />

      <section aria-labelledby="pending" className="space-y-4">
        <h2 id="pending" className="text-2xl">Waiting for review</h2>
        {REVIEW_QUEUE.map((f) => (
          <div key={f.id} className="space-y-2 rounded-[2rem] border border-ink/15 bg-paper p-5 text-sm">
            <div className="flex flex-wrap items-center gap-3">
              <SeverityBadge severity={f.severity} />
              <span className="font-medium">{f.rule_id}</span>
              <span className="text-muted">{f.record_id}</span>
            </div>
            <p>{f.explanation}</p>
            <pre className="overflow-x-auto rounded-xl bg-mist p-2 text-xs">{JSON.stringify(f.evidence, null, 2)}</pre>
            <div className="flex flex-wrap gap-2">
              <button type="button" disabled title="Preview only" aria-label={`Confirm ${f.rule_id} ${f.record_id} (preview only)`}
                className="rounded-full bg-ink px-5 py-1.5 text-mist disabled:opacity-40">Confirm</button>
              <button type="button" disabled title="Preview only" aria-label={`Reject ${f.rule_id} ${f.record_id} (preview only)`}
                className="rounded-full border border-ink/25 px-5 py-1.5 text-ink disabled:opacity-40">Reject</button>
            </div>
          </div>
        ))}
      </section>
    </div>
  );
}
