# Plan: next phase of Vouch AI

This plan adds detection coverage, a statistical layer, a case-linking agent and a reviewer
feedback loop, and keeps every project rule in `CLAUDE.md`: rules find, agents reason; every LLM
call has a fallback; every query is scoped by `org_id`; migrations are applied by hand.

Each phase ends with the same checks: `uv run pytest`, `uv run python ../data_gen/evaluate.py --hard`,
and `npx tsc --noEmit` when the frontend changes. A phase is done only when those pass and the docs
(`README.md`, `ARCHITECTURE.md`, `DATASET.md`) match the code.

## Baseline (2026-10-25, seed 42, 600 POs, `--hard`)

| Measure | Value |
|---|---|
| Tests | 38 passed |
| Rules | 7 |
| `duplicate_payment` precision / recall | 0.62 / 1.00 |
| `off_hours_posting` precision / recall | 0.50 / 1.00 |
| Every other rule | 1.00 / 1.00 |

## Status

| Phase | Title | Status |
|---|---|---|
| 0 | Land the agent evaluator | done |
| 1 | Five designed rules (split, round, three log rules) | done |
| 2 | Fuzzy duplicate detection | done (migration 005 not yet applied to Supabase) |
| 3 | Employee-vendor bank match | done (migration 005 not yet applied to Supabase) |
| 4 | Data integrity checks | todo |
| 5 | Statistical layer (Benford, Isolation Forest) | todo |
| 6 | Investigator agent (linked cases) | todo |
| 7 | Reviewer feedback (suppressions) | todo |
| 8 | Reporter citations, stuck-run recovery, CI | todo |

---

## Phase 0. Land the agent evaluator

`data_gen/evaluate_agents.py` is written but untracked.

- Run it with `--no-llm` and fix anything broken.
- Mention it in `README.md` (Tests and evaluation) and `ARCHITECTURE.md` section 12.

**Done when** it runs cleanly with no API key and the docs list it.

## Phase 1. The five designed rules

`DATASET.md` already designs these, and `audit_logs.csv` is generated but no rule reads it.

| Rule | Logic | Severity | Needs |
|---|---|---|---|
| `split_payment` | Same vendor, two or more payments within 7 days, each within its approver's limit, total above the highest of those limits | high | payments, employees |
| `round_amount` | Whole thousands from 5,000 up, not part of a recurring series (same vendor and amount in 3 or more months) | low | payments |
| `bank_change_before_payment` | Payment to a vendor within 3 days after a `vendor_bank_change` log entry | high | audit_logs |
| `approval_log_mismatch` | No `payment_approve` log entry for the payment, or the log user differs from `approved_by` with no documented delegation in `detail` | medium | audit_logs |
| `approval_after_payment` | `payment_approve` logged after `paid_at` | medium | audit_logs |

Work:

- `backend/app/rules/financial.py`: five functions, registered in `RULES`. Log rules return
  nothing when `audit_logs` is missing or empty, because that table is optional on upload.
- `backend/app/agents/explain.py`: one template per rule.
- `data_gen/generate.py`: plant each kind and write labels. Add `vendor_bank_change` log entries
  (planted ones before a payment; legitimate ones with no payment within 3 days) and delegated
  approvals (hard negative: the log shows a delegate and `detail` says so).
- `policies/company_policies.md`: add `Rules:` lines. `split_payment` goes on 5.2,
  `bank_change_before_payment` on 2.5, `approval_after_payment` on 5.6. Add clause 5.7 (approval
  recorded in the system log) for `approval_log_mismatch` and 4.6 (round-sum invoices) for
  `round_amount`.
- `data_gen/evaluate_agents.py`: add gold clauses for the new rules.
- Re-run the policy ingest.
- Regenerate `data_gen/out`, `out_small` and `out_large`, and update the row and label tables in
  `README.md` and `DATASET.md`.

Decisions:

- Amounts at an approval limit (5,000, 25,000) are round. `round_amount` may flag the
  `at_limit_approvals` negatives. Record those as expected-flagged look-alikes for `round_amount`
  rather than tuning the rule to hide them. Low severity means no review is forced.
- Each planted record still gets exactly one label.

**Done when** every new rule has recall 1.00 on clean data and the `--hard` table shows each new
negative kind handled as expected.

## Phase 2. Fuzzy duplicate detection

Today `duplicate_payment` matches only the same vendor and amount within 7 days. It misses an
invoice paid twice outside the window and an invoice re-keyed with a changed number (a Federal
Reserve OIG review found a vendor adding leading zeros to beat an ERP duplicate check).

- Add `invoice_number` (the vendor's number, text, nullable) to `invoices`:
  `supabase/migrations/005_detection_columns.sql`, `schema.sql`, `services/tables.py`. Uploads
  without the column must still work.
- `duplicate_payment` gains two match types, recorded in `evidence.match`:
  - `same_invoice`: one invoice whose payments total more than the invoice amount (instalments
    that sum to the invoice stay clean), any gap.
  - `rekeyed_invoice`: same vendor, invoice numbers equal after normalising (upper case, strip
    non-alphanumerics and leading zeros), amounts within 1%, different invoice ids.
- Generator: plant the `DATASET.md` mix (4 same invoice, 2 re-keyed, 2 paid 9 to 12 days later).

**Done when** `duplicate_payment` recall is 1.00 on the new mix and repeat orders remain the only
expected-flagged look-alikes.

## Phase 3. Employee-vendor bank match

The standard phantom-vendor test: a vendor's bank account matches an employee's.

- Add `bank_account` to `employees` (migration 005, `schema.sql`, `tables.py`, nullable).
- Rule `employee_vendor_match` (high): vendor bank account equals an employee's. One finding per
  vendor, with `record_type = vendor`, listing the payments made to it.
- Generator: plant 3. Policy: a `Rules:` line on 2.4 or a new 2.6 (conflicts of interest).

**Done when** precision and recall are 1.00 and the frontend shows the new record type correctly.

## Phase 4. Data integrity checks

The PCAOB amendments to AS 1105 (effective for fiscal years beginning on or after 15 December 2025)
focus on whether electronic data can be relied on. An audit should say what it checked about its own
input.

- `backend/app/rules/integrity.py`: `check_integrity(frames) -> list[dict]`. Checks: orphan foreign
  keys (invoice to PO, payment to invoice or vendor, journal to payment), null or duplicate ids, dates
  outside the data's period, negative or zero amounts, debit totals against payment totals.
- Not findings. The detector calls it after loading and logs one `validator` agent step with the
  results. The reporter adds a short "Data checks" section.
- Frontend: show the step on the run page.

**Done when** a test feeds broken frames and gets the expected check results, and the report prints
the section with and without an LLM.

## Phase 5. Statistical layer

Deterministic code, not an LLM, so it fits "rules find". Confidence drops below 1.0 for the first time.

- `uv add scikit-learn`.
- `backend/app/rules/statistical.py`, registered in `RULES` in `financial.py`:
  - `payment_outlier`: Isolation Forest on payment features (log amount, hour, weekday, vendor
    payment count, amount against the vendor's median, days since vendor creation), fixed
    `random_state`. Flags the top 1% with confidence from the score. Severity medium, and
    `requires_review` when confidence is at least 0.8.
- Benford's law is a population test, not a per-record finding. `benford(frames)` computes first
  digit and first-two-digit MAD with Nigrini's thresholds (first digit: 0.006 / 0.012 / 0.015;
  first two digits: nonconforming above 0.0022). It skips with a note below 1,000 payments. Results
  go into an agent step and the report, not into `findings`.
- Update `CLAUDE.md`: findings come from code in `backend/app/rules/`, registered in `RULES`.
- Evaluation: report how many planted anomalies of each rule fall in the outlier set, and the outlier
  rate on clean records. There are no outlier labels, so state that it is a coverage measure.

**Done when** results are identical across two runs with the same seed and the evaluation prints the
coverage table.

## Phase 6. Investigator agent (linked cases)

Fraud often spans entries that are each routine (ForensicBench, EMNLP 2026). This agent groups
findings into cases. It never creates or changes a finding.

- Node `investigator` after `compliance`. Deterministic linking: findings that share a vendor or an
  employee (creator, approver, poster) within 30 days, at least two distinct rules. Score by summed
  severity.
- The LLM writes a two or three sentence narrative per case from the linked findings only. The
  numbers guard from the reporter applies. Template fallback.
- `supabase/migrations/006_cases.sql`: `cases` (id, run_id, org_id, finding_ids, entities, score,
  narrative), RLS read policy by org, added to Realtime.
- API: `GET /runs/{id}/cases`. Frontend: a Cases panel on the run page.
- Generator: plant 2 coordinated schemes (new vendor, bank change, payment by the same clerk out of
  hours) and write `cases.csv` to the private answer key. Evaluate case recall.
- The reporter mentions the top case.

**Done when** both planted schemes come back as cases, with and without an LLM.

## Phase 7. Reviewer feedback

Rejected findings do not change anything today.

- `supabase/migrations/007_suppressions.sql`: `suppressions` (org_id, rule_id, match jsonb, reason,
  created_by). RLS read by org.
- On reject, a reviewer may tick "suppress similar". The match key depends on the rule, for example
  vendor and amount for `duplicate_payment`, poster and weekday for `off_hours_posting`.
- The detector saves matching findings with status `suppressed`. They count as neither open nor
  confirmed, and the report states how many.
- Evaluation: simulate one review round on `--hard` data and report precision before and after.

**Done when** the before-and-after table prints and suppressed findings show on the run page.

## Phase 8. Reporting and robustness

- Reporter cites the clauses of the top findings (roadmap item 2).
- Stuck-run recovery: at startup, mark runs in `planning`, `detecting` or `reporting` older than
  15 minutes as `failed` with a clear error.
- `.github/workflows/ci.yml`: `uv run pytest`, `evaluate.py --hard`, `npx tsc --noEmit`.
- Deferred, not in this plan: worker queue, PDF export, CI against a real Postgres (the schema
  depends on Supabase's `auth` schema).

---

## What cannot be verified here

The Postgres paths (migrations 005 to 007, upload with the new columns, `cases` and `suppressions`
writes, Realtime) and the frontend in a browser need a real Supabase project. Each phase that touches
them says so in its notes, and the migrations must be run by hand in order.

## Progress notes

**Phase 0.** `evaluate_agents.py --no-llm` runs cleanly. Listed in README and ARCHITECTURE.

**Phase 1.** Five rules, templates, generator planting, two new negative kinds (delegated approvals,
legitimate bank changes), clauses 4.6 and 5.7 plus `Rules:` lines on 2.5, 5.2 and 5.6 (42 clauses),
index re-ingested, `tests/test_rules.py` (7 tests), landing page and pipeline labels.
- Clean data: every rule 1.00 / 1.00 across seeds 1, 2, 3, 7, 11, 42 and sizes 300, 600, 1500.
- `--hard` (seed 42, 600): `split_payment` 1.00 / 1.00, `round_amount` 0.50 / 1.00 (the six at-limit
  approvals, recorded as expected-flagged), the three log rules 1.00 / 1.00, every new negative kind as
  expected.
- Citations (embedding, rule-scoped): top-1 82%, top-2 100% over 84 true findings. Without the rule
  filter only 37% of citations name a clause tied to the finding's rule.
- Found and fixed while building: a planted duplicate also matched the split rule. Exact repeats of
  an invoice and amount are now left to `duplicate_payment`.
- Tests: 45 passed. `npx tsc --noEmit` clean. Not seen in a browser.
- `data_gen/out*` are not regenerated yet. They are not tracked by git, so regenerating replaces
  local files that may already be uploaded.
