"use client";

import { useState } from "react";

type Decision = "pending" | "confirmed" | "rejected";

const STAMP: Record<Exclude<Decision, "pending">, { label: string; style: string }> = {
  confirmed: { label: "Confirmed", style: "border-ink text-ink" },
  rejected: { label: "False positive", style: "border-muted text-muted" },
};

// Interactive sample finding for the landing hero: reviewing it stamps the card.
export default function FindingDemo() {
  const [decision, setDecision] = useState<Decision>("pending");
  const stamp = decision === "pending" ? null : STAMP[decision];

  return (
    <div data-decision={decision} className="relative mx-auto w-full max-w-xl rounded-[2rem] border border-ink/15 bg-paper p-6 text-left shadow-[0_30px_60px_-30px_rgba(15,42,36,0.35)]">
      <div className="flex flex-wrap items-center gap-3 text-sm">
        <span className="rounded-full bg-ink px-3 py-1 text-xs font-medium text-mist">High</span>
        <span className="text-xs uppercase tracking-wider text-muted">Sample finding</span>
        <span className="font-medium">duplicate_payment</span>
        <span className="ml-auto text-muted">PAY00612</span>
      </div>
      <p className="mt-4 font-serif text-2xl leading-snug">
        Payment PAY00612 to vendor V014 for 4,820.55 was made 3 days after PAY00598 for the{" "}
        <mark className="mark-hl" data-state={decision}>same amount.</mark>
      </p>
      <dl className="mt-5 grid grid-cols-3 gap-3 rounded-2xl bg-mist p-4 text-sm">
        <div><dt className="text-muted">Vendor</dt><dd className="font-medium">V014</dd></div>
        <div><dt className="text-muted">Amount</dt><dd className="font-medium"><span className="ev-chip">4,820.55</span></dd></div>
        <div><dt className="text-muted">Days apart</dt><dd className="font-medium"><span className="ev-chip">3.0</span></dd></div>
      </dl>
      <div className="mt-5 flex flex-wrap items-center gap-2">
        <button
          type="button"
          aria-pressed={decision === "confirmed"}
          onClick={() => setDecision("confirmed")}
          className="rounded-full bg-ink px-5 py-2 text-sm font-medium text-mist transition hover:bg-ink/85 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ink"
        >
          Confirm
        </button>
        <button
          type="button"
          aria-pressed={decision === "rejected"}
          onClick={() => setDecision("rejected")}
          className="rounded-full border border-ink/25 px-5 py-2 text-sm font-medium transition hover:bg-ink/5 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ink"
        >
          Reject
        </button>
        {decision === "pending" ? (
          <span className="ml-auto self-center text-xs text-muted">Waiting for a reviewer</span>
        ) : (
          <button
            type="button"
            onClick={() => setDecision("pending")}
            className="ml-auto self-center text-xs text-muted underline underline-offset-2 hover:text-ink"
          >
            Undo
          </button>
        )}
      </div>
      <div role="status" className="contents">
        {stamp && (
          <span
            key={decision}
            className={`stamp pointer-events-none absolute bottom-5 right-20 rounded-md border-[3px] bg-paper/80 px-3 py-0.5 font-serif text-2xl ${stamp.style}`}
          >
            {stamp.label}
          </span>
        )}
      </div>
    </div>
  );
}
