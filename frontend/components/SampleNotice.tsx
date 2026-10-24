import type { Kpi } from "@/lib/sample";

export function SampleNotice() {
  return (
    <p role="note" className="rounded-xl bg-sage-soft p-3 text-sm text-ink">
      <span className="font-medium">Sample data.</span>{" "}
      <span className="text-muted">These numbers are placeholders until the backend is connected.</span>
    </p>
  );
}

export function KpiGrid({ items, label }: { items: Kpi[]; label: string }) {
  return (
    <section aria-label={label} className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-4">
      {items.map((k) => (
        <div key={k.id} className="rounded-[2rem] border border-ink/15 bg-paper p-5">
          <p className="text-sm text-muted">{k.label}</p>
          <p className="mt-1 font-serif text-4xl text-ink">{k.value}</p>
          <p className="mt-1 text-xs text-muted">{k.hint}</p>
        </div>
      ))}
    </section>
  );
}
