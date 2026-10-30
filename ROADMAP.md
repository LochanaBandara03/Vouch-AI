# Vouch AI: next-phase plan

Written 2026-10-26. This is a plan only. Nothing in it is implemented.

It answers one question: what should Vouch AI build next so that an audit or finance team
would trust it and pay for it, without turning the project into something big. It builds on
`plan.md` (phases 0 to 8) and replaces that file's status table, which no longer matches the
code (section 1). The project rules in `CLAUDE.md` stay in force: rules find, agents reason;
every LLM and embedding call has a deterministic fallback; every query is scoped by `org_id`;
migrations are applied by hand.

Sizes used below: **S** about half a day, **M** one to two days, **L** three days or more.

---

## 1. Where the code actually stands

### 1.1 What is in the working tree today

| Part | State |
|---|---|
| Rules in `backend/app/rules/financial.py` | 7 rules (the original catalogue) |
| Graph | planner, detector, compliance, request_review, review_gate, reporter |
| Compliance agent and Chroma policy index | built, 40 clauses, rule-scoped citations |
| `data_gen/generate.py` | 7 anomaly kinds, 7 hard-negative kinds |
| `data_gen/evaluate.py`, `evaluate_agents.py` | built |
| Tests | 38 pass; `tests/test_rules.py` fails to import |
| Frontend | landing, login, audits, run page with agent pipeline, review queue, admin |

Baseline, seed 42, 600 POs, `evaluate.py --hard`:

| Rule | Precision | Recall |
|---|---|---|
| duplicate_payment | 0.62 | 1.00 |
| off_hours_posting | 0.50 | 1.00 |
| every other rule | 1.00 | 1.00 |

Both low-precision rules flag planted look-alikes on purpose (repeat orders, month-end weekend
postings). That is the review step's job.

### 1.2 The lost work from plan.md phases 1 to 3

`plan.md` records phases 1 to 3 as done: five new rules, fuzzy duplicate matching, the
employee-vendor bank match, generator planting, policy clauses 4.6 and 5.7, and 45 passing tests.
None of that code is in the tree. The evidence:

- `financial.py`, `generate.py`, `explain.py` and `policies/company_policies.md` all carry the
  same modification time, 2026-10-25 18:44, and match the last commit exactly.
- The reflog shows two `reset: moving to HEAD` entries after that commit. A hard reset discards
  modified tracked files and keeps untracked ones. That is exactly the pattern left behind.
- The untracked files survived: `plan.md`, `backend/tests/test_rules.py`,
  `supabase/migrations/005_detection_columns.sql`.
- `data_gen/out/` was regenerated at 15:34 that day by the lost generator. Its `labels.csv`
  holds 13 rule ids, `employees.csv` has `bank_account`, `invoices.csv` has `invoice_number`,
  `audit_logs.csv` has `vendor_bank_change` rows, and `spec.json` lists 9 negative kinds.
- There are no dangling git objects and no VS Code local-history entries for this project, so
  the code cannot be recovered. It has to be rebuilt.

The rebuild is cheaper than the first build because the spec survived:

| Surviving artefact | What it fixes |
|---|---|
| `tests/test_rules.py` | Exact behaviour of `_invoice_key`, `duplicate_payment` match types, `split_payment`, `round_amount`, `employee_vendor_match`, the three log rules, delegation wording |
| `data_gen/out/*.csv`, `spec.json`, `evaluation.json` | Columns, planted counts, negative kinds, and the scores the rebuilt code must reproduce |
| `plan.md` phases 1 to 3 and progress notes | Thresholds, severities, policy clause numbers, design decisions |
| Migration 005 | The two new columns |

Target after the rebuild, from the lost build's `evaluation.json` on `out` (800 POs): every
new rule 1.00 recall; `round_amount` precision 0.33 (the 12 at-limit approvals are expected
flagged look-alikes); `duplicate_payment` 0.44 and `off_hours_posting` 0.33 on that larger
negative mix.

**This rebuild is increment A below and comes first.** Everything else assumes 13 rules.

---

## 2. What the product has to be

### 2.1 Who would buy it and why

The Big Four are shipping agent platforms into audit at scale (EY's agentic assurance roll-out,
Deloitte Omnia, PwC's GL.ai journal review). Those are closed, expensive and built for their own
engagements. The open space is mid-size companies' internal audit and accounts-payable control
teams, and small and mid-tier audit firms, who need the same tests on their own data and cannot
buy a Big Four platform.

What they judge a tool on, in order:

1. **Coverage of the standard accounts-payable test library.** Duplicate payments, vendor master
   hygiene, segregation of duties, approval thresholds and structuring, ledger completeness,
   journal entry testing. A tool that misses a standard test is not credible, however clever
   the rest is.
2. **Defensibility.** Every finding must carry evidence a reviewer can check, and the audit must
   say what it did to its own inputs. The PCAOB's amendments to AS 1105 and AS 2301 (effective for
   fiscal years beginning on or after 15 December 2025) require auditors who use technology-assisted
   analysis to evaluate the reliability of electronic information and to investigate the items the
   analysis identifies. ISA 240 (Revised), effective for periods beginning on or after
   15 December 2026, keeps journal entry testing and management-override procedures mandatory.
3. **False-positive burden.** Reviewers stop trusting a queue that is mostly noise. Rule-level
   false-positive rates, triage order and a feedback loop matter more than a few extra rules.
4. **A report someone can act on**, with the policy clause each finding breaks.

Vouch AI's edge against the platforms is the thing `CLAUDE.md` already insists on: findings come
from deterministic, inspectable code; the LLM only plans and summarises; a human decides; it runs
with no API key. That is the right story for an audit buyer. The plan keeps it.

### 2.2 Scope discipline

This phase adds **detection depth, a statistical layer, triage and feedback**. It deliberately
does not add infrastructure. Left out: worker queue, PDF export, multi-organisation onboarding,
ERP connectors, fuzzy vendor-name matching libraries, SHAP, and any LLM-based detection.

---

## 3. The plan at a glance

| # | Increment | Kind | Size | Needs | Why it matters |
|---|---|---|---|---|---|
| A | Rebuild phases 1 to 3 from the surviving spec | rules, generator, policy | L | nothing | 13-rule catalogue; the migration already exists |
| B | Data integrity gate (validator step) | rules, graph, report | M | A | AS 1105: say what you checked about the input |
| C | Four more standard tests | rules, generator, policy | M | A | Coverage of the standard AP library |
| D | Statistical and ML layer: Isolation Forest outliers and Benford population test | rules, generator, evaluation | L | A | First findings with confidence below 1.0; the AI part a buyer asks about |
| E | Risk score and triage | store, API, frontend | M | A, C, D | Review queue ordered by what matters |
| F | Reviewer feedback and rule health | schema, API, frontend, evaluation | M | A | Rejected findings finally change something |
| G | Reporter upgrades and the evaluation chapter | agents, evaluation | M | B, D, E | Citations in the report; numbers for the write-up |
| H | Stretch: investigator agent (linked cases) | graph, schema, frontend | L | C, E | Fraud spans routine entries; optional |

Suggested order: A, B, C, D, E, F, G, then H if time allows. B is small and independent, so it
can also be slotted in while A is being verified.

---

## 4. Increments in detail

### A. Rebuild phases 1 to 3

Rebuild exactly what `plan.md` describes, using `tests/test_rules.py` as the executable
specification. Do not redesign; the tests pin the behaviour.

Rules to restore, with the thresholds recorded in `plan.md`:

| Rule | Logic | Severity |
|---|---|---|
| `duplicate_payment` (extended) | Adds `evidence.match`: `same_invoice` (payments on one invoice exceed its amount, any gap), `rekeyed_invoice` (same vendor, normalised invoice numbers equal, amounts within 1%, different invoice ids), plus the existing 7-day window match | high |
| `split_payment` | Same vendor, two or more payments within 7 days, each within its approver's limit, total above the highest of those limits; exact repeats left to the duplicate rule | high |
| `round_amount` | Whole thousands from 5,000, not part of a recurring series (same vendor and amount in 3 or more months) | low |
| `bank_change_before_payment` | Payment within 3 days after a `vendor_bank_change` log entry | high |
| `approval_log_mismatch` | No `payment_approve` log entry, or the log user differs from `approved_by` with no documented delegation in `detail` | medium |
| `approval_after_payment` | `payment_approve` logged after `paid_at` | medium |
| `employee_vendor_match` | Vendor bank account equals an employee's; one finding per vendor listing its payments | high |

Also restore: `_invoice_key` normalisation (upper case, strip non-alphanumerics and leading
zeros); log rules silent when `audit_logs` is missing or empty; `bank_account` and
`invoice_number` optional on upload (`services/tables.py`, `schema.sql`, migration 005);
explanation templates; generator planting for all seven kinds and the two extra negative kinds
(`delegated_approvals`, `legitimate_bank_changes`); clauses 4.6 and 5.7 and the `Rules:` lines
on 2.5, 5.2, 5.6 and 2.4 or 2.6; `GOLD` and `PLANNER_CASES` entries in `evaluate_agents.py`;
the planner prompt's area list; the `RULES` map in `frontend/components/AgentPipeline.tsx`.

Done when: `uv run pytest` passes including `test_rules.py`; `evaluate.py --hard` reproduces the
lost `evaluation.json` pattern (every new rule recall 1.00, at-limit approvals expected-flagged by
`round_amount`); the policy index is re-ingested; migration 005 is applied to Supabase and one
upload with the new columns succeeds.

Protect against a repeat: commit at the end of each phase. The loss happened because three
phases of work sat uncommitted in the tree.

### B. Data integrity gate

An audit should state what it checked about its own input before it reports on it. This is
what the AS 1105 amendments ask of technology-assisted analysis, and it is a one-day job.

- `backend/app/rules/integrity.py` with `check_integrity(frames) -> list[dict]`. Each result:
  `check`, `status` (`pass`, `warn`), `count`, `sample` (up to 5 ids). Checks:
  - orphan references: invoice to PO, payment to invoice, payment to vendor, journal to payment,
    PO and payment creators and approvers to employees
  - null required fields (amounts, dates, ids)
  - dates outside the dataset's own period (earlier than the first PO minus 90 days, or in the
    future relative to the latest record)
  - zero or negative amounts
  - journal debit total against payment total, and per-payment entry totals that differ from
    the payment
  - row-count sanity: payments without invoices as a share, invoices without payments
- These are **not findings**. The detector calls it after loading and logs one `validator`
  step. The reporter adds a short "Data checks" section (template and LLM paths both).
- Frontend: a Validator card in the agent pipeline between Detector's load and its rules.
- Generator: a `dirty` option (`--dirty`) that plants 3 orphan invoices, 3 payments to unknown
  vendors, 2 future-dated journals and 2 negative amounts, with a private `integrity.csv` so
  the evaluator can assert each check fires. Duplicate natural ids cannot be planted, because
  the upload's primary key rejects them; note that in the check's description.

Done when: a test feeds broken frames and gets the expected results; the report prints the
section with and without an LLM; `--dirty` data shows every check firing.

### C. Four more standard tests

These are the tests an accounts-payable auditor expects and the current catalogue lacks. Each is
deterministic, cheap, and has a clean policy home.

| Rule | Logic | Severity | Policy clause | Why |
|---|---|---|---|---|
| `just_under_limit` | Two or more payments within 90 days, same approver and vendor, each between 90% and 99.99% of the approver's limit (equal to the limit stays clean, as already decided). One finding per cluster on the latest payment, `part_ids` in evidence. | medium | 5.1, 5.2 | Structuring under a threshold is the classic approval-limit abuse; a single near-limit payment is normal, a pattern is not |
| `duplicate_vendor_record` | Two vendor ids share a bank account, or share a normalised name (upper case, strip punctuation and the suffixes LTD, LIMITED, INC, LLC, GMBH). One finding per pair, `record_type = vendor`, payments to both listed. | medium | 2.4 | Duplicate master records are how duplicate payments slip past exact-match checks |
| `orphan_journal_entry` | Journal entry on the payables account with no payment, or a `payment_id` that does not exist. | medium | 7.1, 7.3 | ISA 240 journal testing: manual entries with no business document behind them |
| `sequential_invoice_numbers` | Vendor with 5 or more invoices whose numeric invoice numbers, in date order, increase by exactly 1 each time. One finding per vendor. Needs `invoice_number`. | low | 2.1, 4.4 | A vendor whose numbers only ever go to us may have no other customers; a known shell-vendor signal. Weak alone, strong combined with new-vendor and bank-change signals (feeds E) |

Generator additions, all seeded, one label per planted record:

| Kind | Type | Count | How |
|---|---|---|---|
| `just_under_limit` | anomaly | 4 clusters of 2 to 3 | same clerk-manager pair and vendor, amounts at 91% to 99% of the approver's limit, 10 to 50 days apart, each on its own PO and invoice |
| `duplicate_vendor_record` | anomaly | 3 pairs | second vendor id with the same bank account, or name differing only by suffix; payments split across both |
| `orphan_journal_entry` | anomaly | 5 | AP-2000 entries with no payment, posted by a manager in the last 3 days of a quarter |
| `sequential_invoice_numbers` | anomaly | 3 vendors | consecutive numbers; every other vendor gets random numbers with gaps |
| `single_near_limit` | hard negative | 10 | one payment at 90% to 99% of the limit, no cluster: must stay clean |
| `period_end_accruals` | hard negative | 8 | entries on `ACCR-2100` with no payment id: legitimate accruals, must stay clean |
| `similar_vendor_names` | hard negative | 4 | "Vendor 12 Ltd" and "Vendor 120 Ltd" with different banks: the normaliser must not merge them |

Done when: every new rule scores 1.00 recall on clean data and the `--hard` table shows each new
negative kind as expected; clauses have `Rules:` lines; the index is re-ingested; `GOLD`,
`PLANNER_CASES`, the planner prompt and the frontend `RULES` map include the new rules.

### D. Statistical and ML layer

This is the "add some machine learning" part. It stays inside the project's principle because the
model is deterministic code with a fixed seed, its output carries a confidence below 1.0, and
uncertain findings go to the human. No LLM is involved in detection.

**D1. `payment_outlier`: Isolation Forest on payments.**

- `uv add scikit-learn`. Module `backend/app/rules/statistical.py`, registered in `RULES` so the
  planner, detector, explanations and report pick it up.
- Features per payment, computed only from the uploaded frames:
  `log1p(amount)`, hour, weekday, weekend flag, days since the vendor was created, the vendor's
  payment count in the dataset, log ratio of the amount to the vendor's median amount, days since
  the previous payment to the same vendor (capped at 365), amount as a share of the approver's
  limit, the creator's payment count, invoice-to-PO variance where the chain exists.
- `IsolationForest(n_estimators=200, contamination=0.01, random_state=42)`. Skipped with a step
  note when there are fewer than 300 payments.
- Confidence: a linear map of the anomaly score from the contamination threshold (0.5) to the
  most extreme score in the run (1.0). `requires_review` when confidence is at least 0.8, so only
  the strongest third or so of outliers reach the queue. Severity medium.
- Explanation without an extra dependency: the three features with the largest z-score against
  the population, rendered as a sentence ("amount is 4.1 times the vendor's median; posted at
  23:10; vendor created 9 days earlier"). Those three features and their values go into the
  evidence, so the reviewer sees why. SHAP can be added later if wanted; it is not needed to
  ship.
- Deduplication: the detector drops an outlier whose payment is already flagged by a
  deterministic rule in the same run. Outliers add coverage; they must not double-count.
- Evaluation (`evaluate.py`, new section): there are no outlier labels, so this is a coverage
  measure, and the document must say so. Report: for each labelled rule, the share of its planted
  payments that fall in the outlier set; the outlier rate on clean payments; the count of
  unlabelled outliers (the review burden); and a determinism check (two runs, same seed, same
  ids).

**D2. Benford's law as a population test.**

- Benford is a test of a population, not of a record, so it produces no finding. `benford(frames)`
  computes the first-two-digit mean absolute deviation (MAD) on payment amounts of 10 or more and
  classifies it with Nigrini's bands: close conformity up to 0.0012, acceptable to 0.0018,
  marginal to 0.0022, nonconforming above. First-digit bands are 0.006, 0.012, 0.015. It skips
  with a note under 1,000 payments, so the default 600-PO dataset skips and `out_large` does not.
- Output: a `statistics` agent step with the MAD, the class, and the five digit pairs with the
  largest excess, plus a "Population tests" line in the report.
- Generator: a `fabricated` option that plants N invented amounts drawn uniformly from 5,000 to
  9,999 on their own chains. Invented numbers cluster in the high first digits, which is what the
  test is meant to catch. Private `population.csv` records the expected class.
- Evaluation: clean `out_large` should come out close or acceptable; with 150 fabricated amounts it
  should be nonconforming. If clean synthetic data is only marginal, widen the generator's amount
  distribution (`lognormvariate` sigma) rather than loosening the bands, and report the number.

Caveat to carry into the write-up: the Nigrini bands come from secondary sources that agree with
each other (see section 8); cite the book edition when it is to hand.

Done when: results are identical across two runs with the same seed; the coverage table and the
Benford classes print; the run page shows the statistics step; `CLAUDE.md` is updated to say
findings come from code in `backend/app/rules/` registered in `RULES`.

### E. Risk score and triage

A reviewer should see the most dangerous finding first, not the first record id. A composite
score with weights fixed in code (not chosen per run) is the standard, defensible approach.

- `risk_score` (0 to 100) per finding, computed by the detector after all rules:

  | Component | Points |
  |---|---|
  | Severity base | high 60, medium 35, low 15 |
  | Amount | up to 20, from the amount's percentile among the dataset's payments |
  | Vendor signals | +10 vendor created within 90 days of the payment; +10 bank change within 30 days; +5 sequential invoice numbers; +5 duplicate vendor record |
  | Statistical findings | the base is multiplied by the confidence |
  | Cap | 100 |

- Migration `006_risk_score.sql`: `findings.risk_score real not null default 0`; `schema.sql`
  updated. The review queue orders by `risk_score desc`, then severity, then record id.
- Vendor risk profile: `GET /runs/{id}/vendors` returns the top 10 vendors by summed finding
  score with their signals. A small "Vendors to look at" card on the run page.
- Evaluation: on `--hard` data, precision at k for the ordered queue (k = 5, 10, 20) and the mean
  rank of planted anomalies against expected-flagged look-alikes. Ordering is only worth having
  if planted anomalies rank above look-alikes; print it either way.

Done when: the queue order changes visibly on the demo dataset, the precision-at-k table prints,
and the weights are documented in `ARCHITECTURE.md`.

### F. Reviewer feedback and rule health

Today a rejection changes nothing. This is `plan.md` phase 7 plus a measurement the product
needs anyway.

- `007_suppressions.sql`: `suppressions (id, org_id, rule_id, match jsonb, reason, created_by,
  created_at)`, RLS read by org. On reject, the reviewer may tick "suppress similar". The match
  key is per rule: vendor and amount for `duplicate_payment`; poster and weekday for
  `off_hours_posting`; vendor and amount for `round_amount`; vendor for
  `sequential_invoice_numbers`; approver and vendor for `just_under_limit`.
- The detector saves matching findings with status `suppressed`. They count as neither open nor
  confirmed, and the report states how many. The status check constraint gains the value.
- Rule health panel on the review page: per rule over the last 30 days, flagged, confirmed,
  rejected, confirmed rate, and a sort by rejected volume. Practice guidance for alert triage is
  to rank rules by volume times false-positive rate and fix the top of that list first. The
  numbers already exist in `findings`; this is one query and one table.
- Evaluation: simulate one review round against the answer key on `--hard` data, apply the
  suppressions a sensible reviewer would tick, re-run, and print precision before and after per
  rule.

Done when: the before-and-after table prints, suppressed findings show on the run page, and the
panel renders with no reviews yet (empty state).

### G. Reporter upgrades and the evaluation chapter

- The reporter cites the policy clauses of the top findings (roadmap item 2 in `README.md`),
  and gains "Data checks" (B) and "Population tests" (D2) lines. The numbers guard in
  `reporter.py` must accept percentages and MAD values from the facts.
- Stuck-run recovery from `plan.md` phase 8 (mark runs stuck in `planning`, `detecting` or
  `reporting` for over 15 minutes as failed at startup) and the CI workflow stay in scope; they
  are small.
- Evaluation chapter deliverables, all produced by `evaluate.py` and `evaluate_agents.py` with
  `--json`:

  | Table | Source |
  |---|---|
  | Per-rule precision and recall, clean and `--hard`, seeds 1, 2, 3, 7, 11, 42 | `evaluate.py` |
  | Hard-negative handling per kind | `evaluate.py --hard` |
  | Outlier coverage and burden; Benford classes | `evaluate.py` (D) |
  | Queue precision at k | `evaluate.py` (E) |
  | Suppression before and after | `evaluate.py` (F) |
  | Citation top-1 and top-2, rule-scoped against global | `evaluate_agents.py` |
  | Planner precision, recall, exact match, LLM against no LLM | `evaluate_agents.py` |
  | Reporter coverage, invented numbers, fallbacks | `evaluate_agents.py` |
  | Stage latency and reviewer agreement on real runs | `evaluate_agents.py --db` |

### H. Stretch: investigator agent

`plan.md` phase 6, unchanged: deterministic linking of findings that share a vendor or employee
within 30 days across at least two rules, scored by summed risk (now from E), an LLM narrative
with a template fallback, a `cases` table, an endpoint and a card. The generator plants two
coordinated schemes (new vendor, bank change, payment by the same clerk, sequential invoice
numbers) and writes `cases.csv`. Build it only after A to G are verified; it is the largest item
and the only one that adds a graph node.

---

## 5. Dataset plan, consolidated

Everything the generator gains across A to D, so `DATASET.md` can be updated in one pass.

**Columns.** `employees.bank_account`, `invoices.invoice_number` (both from migration 005; optional
on upload). `journal_entries.account` already exists and is used by `orphan_journal_entry` and the
accrual negatives. No other schema change to the financial tables.

**Anomaly kinds (labels.csv).** The 7 current kinds, the 6 from phase A, and the 4 from C: 17 rule
ids. Counts stay small (3 to 10 each) so one dataset holds roughly 100 labels at 800 POs.

**Hard-negative kinds (negatives.csv).** The 7 current kinds, `delegated_approvals` and
`legitimate_bank_changes` from A, and `single_near_limit`, `period_end_accruals` and
`similar_vendor_names` from C: 12 kinds.

**Population-level options.** `--dirty` (B) with `integrity.csv`; `--fabricated N` (D2) with
`population.csv`. Both private, both ignored by the upload like `labels.csv`.

**Rules of the generator that must hold.** Seeded; each planted record gets exactly one label;
chronological renumbering so ids leak nothing; label notes carry no record ids; `verify` in
`create_dataset.py` checks all of it and its spec clamps include the new kinds.

**Regeneration.** `out`, `out_small` and `out_large` are not tracked by git. Regenerate them once
at the end of C, update the row and label tables in `README.md` and `DATASET.md`, and re-upload
to Supabase.

---

## 6. Order of work and checks

| Step | Days | Verify |
|---|---|---|
| A rebuild | 3 | pytest, `evaluate.py --hard` matches the lost evaluation pattern, ingest, one real upload |
| B integrity gate | 1 | pytest, `--dirty` table, report with and without LLM |
| C four tests | 2 | pytest, `--hard` table, ingest, citation top-2 for the new rules |
| D statistical layer | 3 | determinism, coverage table, Benford classes, run page step |
| E risk score | 1.5 | precision at k, migration 006 applied, queue order on the demo data |
| F feedback | 2 | before-and-after table, migration 007 applied, panel empty state |
| G reporter and evaluation | 1.5 | reports with citations, all evaluation tables as JSON |
| H investigator | 3+ | both planted cases found with and without LLM |

Every step ends with `uv run pytest`, `uv run python ../data_gen/evaluate.py --hard`, and
`npx tsc --noEmit` when the frontend changes, then a commit. Docs to keep in step:
`README.md` (rule table, dataset tables, roadmap), `ARCHITECTURE.md` (rules, graph, data model,
weights), `DATASET.md` (status table, kinds), `CLAUDE.md` (where findings come from), the
`ai-engineer` skill.

What cannot be verified without a real Supabase project: migrations 005 to 007, uploads with the
new columns, `suppressions` writes, the `risk_score` ordering in the queue, and the frontend in a
browser. Each step that touches them must say so until it has been run end to end.

---

## 7. Decisions needed before starting

1. **Rebuild A as specified, or trim it.** The spec is complete and the tests exist, so a full
   rebuild is recommended. Trimming means editing `test_rules.py` and `spec.json` too.
2. **Add `scikit-learn` as a dependency** for D1. About 30 MB; CPU only; no network. Recommended.
3. **Contamination 1% and review threshold 0.8** for outliers. These are starting values. The
   coverage table will show whether they are right; adjust once, document the choice.
4. **Confirm H stays a stretch goal.** It is the only item that changes the graph shape.
5. **Frontend scope.** B, D, E and F each add one card or column. If frontend time is short,
   they all work without it; the agent steps and API carry the data.

---

## 8. Sources consulted

Standards and regulators:

- PCAOB, amendments to AS 1105 and AS 2301 on technology-assisted analysis, effective for fiscal
  years beginning on or after 15 December 2025: [implementation page](https://pcaobus.org/oversight/standards/implementation-resources-PCAOB-standards-rules/amendments-related-to-aspects-of-designing-and-performing-audit-procedures-that-involve-technology-assisted-analysis-of-information-in-electronic-form),
  [SEC approval order 34-100774](https://sec.gov/files/rules/pcaob/2024/34-100774.pdf),
  [PCAOB policy statement on reliability of external electronic information](https://pcaobus.org/news-events/news-releases/news-release-detail/pcaob-posts-board-policy-statement-on-evaluating-the-reliability-of-external-electronic-information-provided-by-the-company),
  [Journal of Accountancy summary of the implementation guidance](https://www.journalofaccountancy.com/news/2025/oct/pcaob-publishes-guidance-related-to-audit-evidence-amendments/).
- ISA 240 (Revised) and journal entry testing: [ICAEW, journals testing and automated tools](https://www.icaew.com/technical/audit-and-assurance/faculty/audit-and-beyond/audit-and-beyond-archive/audit-and-beyond-2022/audit-and-beyond-october-2022/journals-testing-meeting-isa-240-and-the-role-of-automated-software-tools),
  [ICAEW, management override](https://www.icaew.com/technical/audit-and-assurance/faculty-resources/implementing-isas/management-override),
  [MindBridge summary of ISA 240 (Revised)](https://www.mindbridge.ai/?p=11369). The effective date
  (periods beginning on or after 15 December 2026) comes from secondary commentary; confirm against
  the IAASB text.

Benford's law thresholds (secondary sources that agree with each other; cite Nigrini, *Benford's
Law*, 2012, when available):

- [Severe testing of Benford's law (arXiv 2202.05237)](https://arxiv.org/pdf/2202.05237), first digit 0.015 and first-two digits 0.0022 nonconformity thresholds.
- [Benford's Law: textbook exercises (arXiv 1311.4787)](https://arxiv.org/pdf/1311.4787), first-digit bands 0.006, 0.012, 0.015.
- [benford.analysis R package, MAD.conformity](https://cloud.r-project.org/web/packages/benford.analysis/refman/benford.analysis.html), first-two-digit bands 0.0012, 0.0018, 0.0022.

Isolation Forest and explainability for audit:

- [Explainable AI for anomaly detection in banking transactions, an internal audit perspective (arXiv 2607.13469)](https://arxiv.org/pdf/2607.13469): Isolation Forest with SHAP and an auditor dashboard, on synthetic data.
- [AI anomaly detection in SAP transactional data, practitioner guide](https://ghost.aixsap.com/ai-anomaly-detection-sap-transactional-data/): feature choices, pairing with z-score and Benford checks.

Accounts-payable practice (vendor and practitioner sources; useful for test design, not as
evidence of effectiveness):

- Duplicate payments and normalisation: [Corpay](https://www.corpay.com/en-AU/resources/blog/duplicate-payment-detection), [fuzzy matching in AP](https://invoicedataextraction.com/blog/fuzzy-matching-accounts-payable), [duplicate payment prevention](https://invoicedataextraction.com/blog/duplicate-payment-prevention).
- Vendor master red flags, sequential invoice numbers, bank-change flip-flops: [Case IQ, 16 ways to identify fictitious vendors](https://caseiq.com/resources/cheat-sheet-16-ways-to-identify-fictitious-vendors), [Diligent, identifying AP fraud](https://www.diligent.com/insights/fraud/identify-accounts-payable-fraud), [Oversight, vendor master risk](https://www.oversightsystems.com/insights/vendor-master-risk), [AGA master risk tables](https://www.agacgfm.org/Resources/intergov/FraudPrevention/BestPractices/MasterRiskTables.aspx).
- Journal testing indicators (self-approved, round, backdated, out of hours): [KNIME audit course, journal testing](https://nodepit.com/workflow/com.knime.hub/Users/knime/Education/Courses/Short%20Course%20-%20Audit%20with%20KNIME%20Analytics%20Platform%20-%20Basics/Solution%20-%20Journal%20Testing%20&%20Reporting), [CaseWare journal entry relevance ranking](https://docs.caseware.com/2020/webapps/31/en/Engagements/Accounts-and-Analysis/journal-entry-relevance-ranking.htm).
- Composite risk scores with policy-level weights: [Reform, building a vendor risk scoring framework](https://www.reform.app/blog/how-to-build-vendor-risk-scoring-framework), [Hyperbots, vendor risk scoring](https://www.hyperbots.com/glossary/vendor-risk-scoring).
- Alert triage and rule-level false-positive measurement: [ShieldLabs, measure first](https://shieldlabs.ai/blog/reduce-false-positives).

Market context and benchmarks:

- Big Four agent platforms: [Accounting Today, EY assurance AI agents](https://www.accountingtoday.com/news/all-ey-assurance-professionals-will-now-have-access-to-ai-agents), [Thomson Reuters, how firms use AI](https://tax.thomsonreuters.com/blog/how-do-different-accounting-firms-use-ai-tri/), [ChatFin overview of Big Four agents](https://chatfin.ai/blog/big-four-ai-agents-for-finance-teams-2026-deloitte-ey-kpmg-pwc/) (vendor blog; figures secondhand).
- Agent provenance and oversight evidence: [Responsible agentic AI requires explicit provenance (arXiv 2605.17169)](https://arxiv.org/pdf/2605.17169), [Auditable agents (arXiv 2604.05485)](https://arxiv.org/pdf/2604.05485).
- Benchmarks for LLM agents on accounting fraud, relevant to the evaluation chapter's framing:
  [ForensicBench (EMNLP 2026 industry)](https://aclanthology.org/2026.emnlp-industry.147/), best open model about 35% entry-F1 on journal-entry fraud, which supports keeping detection deterministic;
  [AuditCopilot (arXiv 2512.02726)](https://arxiv.org/pdf/2512.02726); [AuditFraudBench (arXiv 2606.08345)](https://arxiv.org/pdf/2606.08345).
