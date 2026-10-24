import type { ReactNode } from "react";

const TOKEN = /(\*\*[^*]+\*\*|\$[\d,]+(?:\.\d{2})?)/g;
const BULLET = /^\s*[-*•]\s+(.*)$/;

function inline(text: string): ReactNode[] {
  return text.split(TOKEN).filter(Boolean).map((part, i) => {
    if (part.startsWith("**") && part.endsWith("**")) {
      return (
        <mark key={i} className="rounded bg-sage-soft px-1 font-semibold text-ink">
          {part.slice(2, -2)}
        </mark>
      );
    }
    if (part.startsWith("$")) {
      return <span key={i} className="font-medium tabular-nums text-ink">{part}</span>;
    }
    return <span key={i}>{part}</span>;
  });
}

export default function ReportText({ text }: { text: string }) {
  const blocks: ReactNode[] = [];
  let items: string[] = [];

  const flush = () => {
    if (items.length === 0) return;
    blocks.push(
      <ul key={blocks.length} className="space-y-2">
        {items.map((item, i) => (
          <li key={i} className="flex gap-3">
            <span aria-hidden className="mt-2.5 size-1.5 shrink-0 rounded-full bg-ink/60" />
            <span className="min-w-0">{inline(item)}</span>
          </li>
        ))}
      </ul>,
    );
    items = [];
  };

  for (const line of text.split("\n")) {
    const bullet = line.match(BULLET);
    if (bullet) {
      items.push(bullet[1]);
      continue;
    }
    flush();
    const trimmed = line.trim();
    if (!trimmed) continue;
    const headline = blocks.length === 0;
    blocks.push(
      <p key={blocks.length} className={headline ? "text-base font-medium leading-7" : "leading-7"}>
        {inline(trimmed)}
      </p>,
    );
  }
  flush();

  return <div className="max-w-prose space-y-4 text-[15px] text-ink">{blocks}</div>;
}
