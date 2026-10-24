"use client";

import { useCallback, useEffect, useState } from "react";
import { SeverityBadge } from "@/components/Badges";
import Shell from "@/components/Shell";
import { api, Finding } from "@/lib/api";

function Queue() {
  const [items, setItems] = useState<Finding[]>([]);
  const [notes, setNotes] = useState<Record<string, string>>({});
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => setItems(await api.reviewQueue()), []);
  useEffect(() => { load().catch((e) => setError(e.message)); }, [load]);

  async function decide(id: string, decision: "approved" | "rejected") {
    setError(null);
    try {
      await api.review(id, decision, notes[id] ?? "");
      await load();
    } catch (e) { setError((e as Error).message); }
  }

  return (
    <div className="space-y-4">
      <h1 className="text-lg font-semibold">Review queue</h1>
      {error && <p className="rounded bg-red-50 p-3 text-sm text-red-700">{error}</p>}
      {items.length === 0 && <p className="text-sm text-slate-500">Nothing waiting for review.</p>}
      {items.map((f) => (
        <div key={f.id} className="space-y-2 rounded-lg border bg-white p-4 text-sm">
          <div className="flex items-center gap-3">
            <SeverityBadge severity={f.severity} />
            <span className="font-medium">{f.rule_id}</span>
            <span className="text-slate-500">{f.record_id}</span>
          </div>
          <p>{f.explanation}</p>
          <pre className="overflow-x-auto rounded bg-slate-50 p-2 text-xs">{JSON.stringify(f.evidence, null, 2)}</pre>
          <div className="flex gap-2">
            <input placeholder="Note (optional)" value={notes[f.id] ?? ""}
              onChange={(e) => setNotes({ ...notes, [f.id]: e.target.value })}
              className="flex-1 rounded border px-3 py-1.5" />
            <button onClick={() => decide(f.id, "approved")} className="rounded bg-green-700 px-3 py-1.5 text-white">Confirm</button>
            <button onClick={() => decide(f.id, "rejected")} className="rounded bg-slate-600 px-3 py-1.5 text-white">Reject</button>
          </div>
        </div>
      ))}
    </div>
  );
}

export default function Page() {
  return <Shell><Queue /></Shell>;
}
