import Link from "next/link";
import Logo from "@/components/Logo";

const STEPS = [
  { n: "01", title: "Upload", body: "Drop in purchase orders, invoices, payments, journal entries, plus employees and vendors as CSVs." },
  { n: "02", title: "Plan", body: "A planner agent picks the checks that fit your audit scope. With no scope given, all checks run." },
  { n: "03", title: "Detect", body: "Deterministic rules scan every record and attach the evidence." },
  { n: "04", title: "Review", body: "High-risk findings pause the audit until a human confirms or rejects them." },
  { n: "05", title: "Report", body: "A reporter writes the summary from all findings except the ones reviewers rejected." },
];

const RULES = [
  { name: "Duplicate payment", note: "Same vendor and amount within 7 days", sev: "High" },
  { name: "Segregation of duties", note: "Created and approved by one person", sev: "High" },
  { name: "Approval limit breach", note: "Amount above the approver's limit", sev: "High" },
  { name: "Ghost vendor", note: "Paid, but never ordered from", sev: "High" },
  { name: "Invoice vs PO mismatch", note: "More than 5% away from the order", sev: "Medium" },
  { name: "Unrecorded payment", note: "Paid with no journal entry", sev: "Medium" },
  { name: "Off-hours posting", note: "Weekend or overnight journals", sev: "Low" },
];

const FAQ = [
  {
    q: "Does an LLM decide what is a finding?",
    a: "No. Findings come from deterministic rules that return the exact records behind them. LLMs only plan the audit and write the summary, and both have a fallback that works without one.",
  },
  {
    q: "What happens when a reviewer is not around?",
    a: "The audit checkpoints to the database and stops. Nothing waits in memory, so a reviewer can respond minutes or days later and the audit resumes from the saved state.",
  },
  {
    q: "Who can see my data?",
    a: "Every query is scoped to your organisation, and the raw financial tables cannot be read from the browser at all. Access is split across three roles: admin, auditor and reviewer.",
  },
  {
    q: "Can I check how well it detects problems?",
    a: "Yes. The project ships a seeded data generator that plants known anomalies and keeps a private answer key, so precision and recall are measured per rule.",
  },
];

const sevStyle: Record<string, string> = {
  High: "bg-ink text-mist",
  Medium: "bg-lime text-ink",
  Low: "bg-sage text-ink",
};

function Button({ href, children, tone = "dark" }: { href: string; children: React.ReactNode; tone?: "dark" | "light" }) {
  const style = tone === "dark" ? "bg-ink text-mist hover:bg-ink/85" : "bg-mist text-ink hover:bg-white";
  return (
    <Link href={href} className={`inline-flex items-center rounded-full px-6 py-3 text-base font-medium transition ${style}`}>
      {children}
    </Link>
  );
}

function FindingCard() {
  return (
    <div className="mx-auto w-full max-w-xl rounded-[2rem] border border-ink/15 bg-paper p-6 text-left shadow-[0_30px_60px_-30px_rgba(15,42,36,0.35)]">
      <div className="flex flex-wrap items-center gap-3 text-sm">
        <span className="rounded-full bg-ink px-3 py-1 text-xs font-medium text-mist">High</span>
        <span className="text-xs uppercase tracking-wider text-muted">Sample finding</span>
        <span className="font-medium">duplicate_payment</span>
        <span className="ml-auto text-muted">PAY00612</span>
      </div>
      <p className="mt-4 font-serif text-2xl leading-snug">
        Payment PAY00612 to vendor V014 for 4,820.55 was made 3 days after PAY00598 for the same amount.
      </p>
      <dl className="mt-5 grid grid-cols-3 gap-3 rounded-2xl bg-mist p-4 text-sm">
        <div><dt className="text-muted">Vendor</dt><dd className="font-medium">V014</dd></div>
        <div><dt className="text-muted">Amount</dt><dd className="font-medium">4,820.55</dd></div>
        <div><dt className="text-muted">Days apart</dt><dd className="font-medium">3.0</dd></div>
      </dl>
      <div className="mt-5 flex flex-wrap items-center gap-2" aria-hidden="true">
        <span className="rounded-full bg-ink px-5 py-2 text-sm font-medium text-mist">Confirm</span>
        <span className="rounded-full border border-ink/25 px-5 py-2 text-sm font-medium">Reject</span>
        <span className="ml-auto self-center text-xs text-muted">Waiting for a reviewer</span>
      </div>
    </div>
  );
}

export default function Landing() {
  return (
    <div className="overflow-x-hidden">
      <div className="bg-lime px-4 py-2 text-center text-sm">
        Every finding ships with its evidence. <a href="#how" className="underline underline-offset-2">See how it works</a>
      </div>

      <nav className="mx-auto flex max-w-6xl items-center gap-8 px-6 py-5">
        <Logo />
        <div className="ml-6 hidden gap-7 text-[0.95rem] md:flex">
          <a href="#how" className="hover:opacity-60">How it works</a>
          <a href="#rules" className="hover:opacity-60">Checks</a>
          <a href="#review" className="hover:opacity-60">Human review</a>
          <a href="#faq" className="hover:opacity-60">FAQ</a>
        </div>
        <div className="ml-auto flex items-center gap-4">
          <Link href="/login" className="hidden text-[0.95rem] hover:opacity-60 sm:block">Sign in</Link>
          <Button href="/login">Get started</Button>
        </div>
      </nav>

      <header className="mx-auto max-w-5xl px-6 pb-24 pt-16 text-center md:pt-24">
        <p className="mb-6 text-sm uppercase tracking-[0.2em] text-muted">Multi-agent financial audit</p>
        <h1 className="text-6xl leading-[0.95] sm:text-7xl md:text-[8rem] md:leading-[0.9]">
          Agents find it. <em>You decide.</em>
        </h1>
        <p className="mx-auto mt-8 max-w-2xl text-lg text-ink/75 md:text-xl">
          Vouch AI audits your procure-to-pay data end to end. Every finding comes with its evidence, and the
          high-risk ones wait for a human to confirm them before the report is written.
        </p>
        <div className="mt-10 flex flex-wrap justify-center gap-3">
          <Button href="/login">Start an audit</Button>
          <Link href="#how" className="inline-flex items-center rounded-full border border-ink/25 px-6 py-3 text-base font-medium hover:bg-ink/5">
            How it works
          </Link>
        </div>
        <div className="mt-20"><FindingCard /></div>
      </header>

      <section className="mx-auto max-w-6xl px-6">
        <div className="grid gap-px overflow-hidden rounded-[2.5rem] bg-sage md:grid-cols-3">
          {[
            ["7", "audit checks, each one deterministic and explainable"],
            ["100%", "of findings link back to the exact records behind them"],
            ["0", "findings invented by an LLM"],
          ].map(([big, small]) => (
            <div key={big} className="bg-paper p-10">
              <div className="font-serif text-7xl leading-none">{big}</div>
              <p className="mt-4 text-ink/70">{small}</p>
            </div>
          ))}
        </div>
      </section>

      <section id="how" className="mx-auto max-w-6xl px-6 py-28">
        <h2 className="max-w-3xl text-5xl leading-[1] md:text-7xl">
          From raw tables to a signed-off report, <em>in five steps.</em>
        </h2>
        <div className="mt-14 grid gap-4 md:grid-cols-5">
          {STEPS.map((s) => (
            <div key={s.n} className="rounded-[2rem] border border-ink/15 bg-paper p-6">
              <div className="text-sm text-muted">{s.n}</div>
              <h3 className="mt-6 text-3xl">{s.title}</h3>
              <p className="mt-3 text-[0.95rem] text-ink/70">{s.body}</p>
            </div>
          ))}
        </div>
      </section>

      <section className="mx-auto max-w-6xl px-6">
        <div className="grid gap-4 md:grid-cols-3">
          {[
            ["Rules find,", "agents reason.", "Detection is plain code that returns evidence. LLMs plan the audit and write the summary. They never create a finding."],
            ["Works", "without an LLM.", "Every model call has a deterministic fallback, so demos and tests need no API key and no network."],
            ["Nothing blocks", "while you review.", "The audit checkpoints and stops. Respond in minutes or days, and it picks up exactly where it left off."],
          ].map(([a, b, body]) => (
            <div key={a} className="rounded-[2.5rem] bg-sage-soft p-9">
              <h3 className="text-4xl leading-[1.05]">{a} <em>{b}</em></h3>
              <p className="mt-5 text-ink/75">{body}</p>
            </div>
          ))}
        </div>
      </section>

      <section id="rules" className="mx-auto max-w-6xl px-6 py-28">
        <h2 className="max-w-3xl text-5xl leading-[1] md:text-7xl">
          The gaps between your tables, <em>checked.</em>
        </h2>
        <p className="mt-6 max-w-xl text-lg text-ink/70">
          Control failures hide between purchase orders, invoices, payments and journals. These checks look there.
        </p>
        <div className="mt-12 divide-y divide-ink/15 rounded-[2.5rem] border border-ink/15 bg-paper">
          {RULES.map((r) => (
            <div key={r.name} className="flex flex-wrap items-center gap-x-6 gap-y-1 px-8 py-5">
              <span className="font-serif text-2xl">{r.name}</span>
              <span className="text-ink/65">{r.note}</span>
              <span className={`ml-auto rounded-full px-3 py-1 text-xs font-medium ${sevStyle[r.sev]}`}>{r.sev}</span>
            </div>
          ))}
        </div>
      </section>

      <section id="review" className="mx-auto max-w-6xl px-6">
        <div className="rounded-[2.5rem] bg-ink p-10 text-mist md:p-16">
          <h2 className="max-w-3xl text-5xl leading-[1] md:text-7xl">
            High risk needs a human. <em className="text-lime">So the audit waits.</em>
          </h2>
          <div className="mt-12 grid gap-8 md:grid-cols-3">
            {[
              ["Pause", "High-severity findings move to a review queue and the audit stops at a checkpoint."],
              ["Decide", "Reviewers confirm or reject each finding, optionally with a note. Rejections count as false positives."],
              ["Resume", "The moment the last finding is reviewed, the audit continues and writes the report."],
            ].map(([t, body]) => (
              <div key={t}>
                <h3 className="text-3xl text-lime">{t}</h3>
                <p className="mt-3 text-mist/75">{body}</p>
              </div>
            ))}
          </div>
        </div>
      </section>

      <section className="mx-auto max-w-6xl px-6 py-28">
        <div className="grid items-start gap-10 md:grid-cols-2">
          <h2 className="text-5xl leading-[1] md:text-7xl">
            Your data <em>stays yours.</em>
          </h2>
          <div className="space-y-6 text-lg text-ink/75">
            <p>Every query is scoped to your organisation, and the raw financial tables are never readable from the browser.</p>
            <p>Three roles keep duties apart: auditors run audits, reviewers decide on findings, and admins manage access.</p>
            <p>Sign-in uses signed JWTs, and role changes take effect on the very next request.</p>
          </div>
        </div>
      </section>

      <section id="faq" className="mx-auto max-w-4xl px-6 pb-28">
        <h2 className="text-center text-5xl md:text-7xl">Good <em>questions.</em></h2>
        <div className="mt-12 divide-y divide-ink/15 border-y border-ink/15">
          {FAQ.map((f) => (
            <details key={f.q} className="group py-6">
              <summary className="flex cursor-pointer list-none items-center justify-between gap-6 font-serif text-2xl md:text-3xl">
                {f.q}
                <span className="text-3xl transition group-open:rotate-45">+</span>
              </summary>
              <p className="mt-4 max-w-2xl text-lg text-ink/70">{f.a}</p>
            </details>
          ))}
        </div>
      </section>

      <section className="mx-auto max-w-6xl px-6 pb-20">
        <div className="rounded-[2.5rem] bg-lime px-8 py-20 text-center">
          <h2 className="text-5xl leading-[1] md:text-7xl">
            Audit everything. <em>Trust what you can prove.</em>
          </h2>
          <div className="mt-10"><Button href="/login">Get started</Button></div>
        </div>
      </section>

      <footer className="mx-auto flex max-w-6xl flex-wrap items-center gap-4 px-6 pb-12 text-sm text-muted">
        <span className="text-ink"><Logo size={26} className="text-2xl" /></span>
        <span>Agents find it. Evidence proves it. You decide.</span>
        <Link href="/login" className="ml-auto hover:text-ink">Sign in</Link>
      </footer>
    </div>
  );
}
