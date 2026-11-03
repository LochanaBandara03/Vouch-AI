"use client";

import { useEffect, useRef, useState } from "react";

type Flag = { rule: string; note: string; sev: "High" | "Medium" | "Low" };
type Row = { id: string; vendor: string; amount: string; date: string; flag?: Flag };

const ROWS: Row[] = [
  { id: "PAY00598", vendor: "V014", amount: "4,820.55", date: "4 Mar" },
  { id: "PAY00601", vendor: "V022", amount: "1,250.00", date: "4 Mar" },
  { id: "PAY00605", vendor: "V999", amount: "9,300.00", date: "5 Mar", flag: { rule: "Ghost vendor", note: "Paid, but never ordered from", sev: "High" } },
  { id: "PAY00609", vendor: "V031", amount: "310.40", date: "6 Mar", flag: { rule: "Unrecorded payment", note: "No journal entry", sev: "Medium" } },
  { id: "PAY00612", vendor: "V014", amount: "4,820.55", date: "7 Mar", flag: { rule: "Duplicate payment", note: "Matches PAY00598, 3 days apart", sev: "High" } },
  { id: "PAY00615", vendor: "V022", amount: "760.00", date: "9 Mar" },
];

const SEV_STYLE: Record<Flag["sev"], string> = {
  High: "bg-ink text-mist",
  Medium: "bg-lime text-ink",
  Low: "bg-sage text-ink",
};

const STEP_MS = 850;
const FINDINGS = ROWS.filter((r) => r.flag);
const HIGH = FINDINGS.filter((r) => r.flag?.sev === "High").length;

// Landing-page ledger that plays one scan when it scrolls into view. step: -1 idle, 0..n-1 scanning a row, n done.
export default function RuleScan() {
  const box = useRef<HTMLDivElement>(null);
  const [started, setStarted] = useState(false);
  const [reduced, setReduced] = useState(false);
  const [step, setStep] = useState(-1);
  const done = step >= ROWS.length;

  useEffect(() => {
    setReduced(window.matchMedia("(prefers-reduced-motion: reduce)").matches);
    const el = box.current;
    if (!el) return;
    const io = new IntersectionObserver(
      ([entry]) => {
        if (!entry.isIntersecting) return;
        setStarted(true);
        io.disconnect();
      },
      { threshold: 0.5 },
    );
    io.observe(el);
    return () => io.disconnect();
  }, []);

  useEffect(() => {
    if (started) setStep(reduced ? ROWS.length : 0);
  }, [started, reduced]);

  useEffect(() => {
    if (step < 0 || done) return;
    const t = setTimeout(() => setStep((s) => s + 1), STEP_MS);
    return () => clearTimeout(t);
  }, [step, done]);

  return (
    <div ref={box} className="rounded-[2rem] border border-ink/15 bg-paper p-5 shadow-[0_30px_60px_-30px_rgba(15,42,36,0.35)] md:p-6">
      <ul className="divide-y divide-ink/10">
        {ROWS.map((r, i) => {
          const current = i === step;
          const checked = i < step;
          const flagged = r.flag && i <= step;
          return (
            <li
              key={r.id}
              className={`flex flex-wrap items-center gap-x-4 gap-y-1 rounded-xl px-3 py-3 transition-colors duration-300 ${
                current ? "bg-lime/40" : flagged ? "bg-mist" : ""
              }`}
            >
              <span className="w-4 text-center text-sm text-muted" aria-hidden="true">
                {checked && !r.flag ? "✓" : ""}
              </span>
              <span className="font-serif text-xl">{r.id}</span>
              <span className="text-sm text-muted">{r.vendor}</span>
              <span className="text-sm font-medium">{r.amount}</span>
              <span className="text-sm text-muted">{r.date}</span>
              {flagged && r.flag && (
                <span className="agent-in ml-auto flex items-center gap-2">
                  <span className="hidden text-sm text-ink/65 sm:inline">{r.flag.note}</span>
                  <span className={`rounded-full px-3 py-1 text-xs font-medium ${SEV_STYLE[r.flag.sev]}`}>{r.flag.rule}</span>
                </span>
              )}
            </li>
          );
        })}
      </ul>
      <div className="mt-4 flex items-center gap-4 border-t border-ink/10 px-3 pt-4 text-sm">
        <p role="status" className="text-ink/75">
          {done ? (
            <span className="agent-in inline-block">
              {FINDINGS.length} findings. {HIGH} high-severity are waiting for a reviewer.
            </span>
          ) : step >= 0 ? (
            `Checking ${ROWS[step].id}...`
          ) : (
            "Ready to scan 6 payments."
          )}
        </p>
        {done && !reduced && (
          <button
            type="button"
            onClick={() => setStep(0)}
            className="ml-auto rounded-full border border-ink/25 px-4 py-1.5 text-sm font-medium transition hover:bg-ink/5 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ink"
          >
            Replay scan
          </button>
        )}
      </div>
    </div>
  );
}
