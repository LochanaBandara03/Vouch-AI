"use client";

import { useCallback, useEffect, useState } from "react";
import { SeverityBadge } from "@/components/Badges";
import SampleReview from "@/components/SampleReview";
import Shell from "@/components/Shell";
import { api, Finding } from "@/lib/api";

// Set to false to show the live review queue instead of the placeholder dashboard.
const SHOW_SAMPLE_DASHBOARD = true;

function Queue() {
  const [items, setItems] = useState<Finding[] | null>(null);
  const [notes, setNotes] = useState<Record<string, string>>({});
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  const load = useCallback(async () => setItems(await api.reviewQueue()), []);
  useEffect(() => { load().catch((e) => setError(e.message)); }, [load]);

  async function decide(id: string, decision: "approved" | "rejected") {
    setError(null);
    setNotice(null);
    try {
      const res = await api.review(id, decision, notes[id] ?? "");
      if (res.run_resumed) setNotice("The audit resumed and the report is being written.");
      await load();
    } catch (e) { setError((e as Error).message); }
  }

  return (
    <div className="space-y-4">
      <h1 className="text-lg font-semibold">Review queue</h1>
      {error && <p role="alert" className="rounded-xl border border-red-200 bg-red-50 p-3 text-sm text-red-900">{error}</p>}
      {notice && <p role="status" className="rounded-xl bg-sage-soft p-3 text-sm text-ink">{notice}</p>}
      {items === null && !error && <p className="text-sm text-muted">Loading…</p>}
      {items?.length === 0 && <p className="text-sm text-muted">Nothing waiting for review.</p>}
      {items?.map((f) => (
        <div key={f.id} className="space-y-2 rounded-[2rem] border border-ink/15 bg-paper p-5 text-sm">
          <div className="flex flex-wrap items-center gap-3">
            <SeverityBadge severity={f.severity} />
            <span className="font-medium">{f.rule_id}</span>
            <span className="text-muted">{f.record_id}</span>
          </div>
          <p>{f.explanation}</p>
          <pre className="overflow-x-auto rounded-xl bg-mist p-2 text-xs">{JSON.stringify(f.evidence, null, 2)}</pre>
          <div className="flex flex-wrap gap-2">
            <input placeholder="Note (optional)" aria-label={`Review note for ${f.rule_id} ${f.record_id}`} value={notes[f.id] ?? ""}
              onChange={(e) => setNotes({ ...notes, [f.id]: e.target.value })}
              className="min-w-0 flex-1 rounded-full border border-ink/25 bg-mist px-4 py-1.5" />
            <button onClick={() => decide(f.id, "approved")} className="rounded-full bg-ink px-5 py-1.5 text-mist hover:bg-ink/85">Confirm</button>
            <button onClick={() => decide(f.id, "rejected")} className="rounded-full border border-ink/25 px-5 py-1.5 text-ink hover:bg-sage-soft">Reject</button>
          </div>
        </div>
      ))}
    </div>
  );
}

export default function Page() {
  return <Shell>{SHOW_SAMPLE_DASHBOARD ? <SampleReview /> : <Queue />}</Shell>;
}
