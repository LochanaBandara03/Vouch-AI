import type { Finding } from "@/lib/api";

export default function PolicyRefs({ refs }: { refs: Finding["policy_refs"] }) {
  if (!refs?.length) return null;
  return (
    <ul className="flex flex-wrap gap-2" aria-label="Policy clauses">
      {refs.map((r) => (
        <li key={r.clause} className="rounded-full border border-ink/20 px-3 py-0.5 text-xs text-ink">
          Policy {r.clause} · {r.title}
        </li>
      ))}
    </ul>
  );
}
