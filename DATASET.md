# Synthetic dataset

> **Status.** This file is the target design. What `generate.py` produces today:
>
> | Part | State |
> |---|---|
> | Tables incl. `audit_logs`, seven anomaly types, answer key | built |
> | Chronological renumbering of payment and entry IDs (leakage control) | built |
> | Hard negatives for the seven rules (`--hard`): month-end weekend postings, repeat orders, within-tolerance variance, instalments, at-limit approvals, monthly rent, late-evening logins | built, written to private `negatives.csv` |
> | Data-creation agent (`create_dataset.py`) | built |
> | `round_amount`, `split_payment`, `bank_change_before_payment`, `approval_log_mismatch`, `approval_after_payment`, delegated approvals | not built: no rule code yet |
> | `policies/company_policies.md` | not written (final-phase RAG) |
>
> Numbers below (93 labels, 0.87 / 0.96) describe the full target, not the current output. Current
> output with `--hard`, seed 42, 600 POs: 51 labels, 120 negative records, duplicate_payment
> precision 0.62, off_hours_posting precision 0.50, recall 1.00 everywhere. duplicate_payment's
> false positives are repeat orders flagged `same_amount` at medium severity; in the review queue
> (high only) its precision is 0.89 at seed 42, and 0.98 at `--pos 6000 --scale 10`.

`generate.py` builds one fictional company's year of procure-to-pay activity,
plants known problems, and writes an answer key. Default size (`--pos 1500`,
seed 42): about 13,500 rows across seven tables.

## Tables

| File | Rows | Columns |
|---|---|---|
| employees | 25 | employee_id, name, department, role, approval_limit, bank_account |
| vendors | 65 | vendor_id, name, country, bank_account, created_at |
| purchase_orders | ~1,530 | po_id, vendor_id, created_by, amount, created_at |
| invoices | ~1,535 | invoice_id, po_id, vendor_id, amount, invoice_date |
| payments | ~1,560 | payment_id, invoice_id, vendor_id, amount, paid_at, created_by, approved_by |
| journal_entries | ~1,550 | entry_id, payment_id, account, debit, credit, posted_at, posted_by |
| audit_logs | ~7,200 | log_id, ts, user_id, action, entity_type, entity_id, detail |
| labels (private) | 93 | anomaly_id, rule_id, record_type, record_id, note |

`audit_logs` is the company's system activity log. Actions: `po_create`,
`payment_create`, `payment_approve`, `journal_post`, `vendor_bank_change`,
`login`. Audits reconcile it against the records.

## Planted anomalies (93 labels)

| Rule | Labels | Notes |
|---|---|---|
| duplicate_payment | 8 | 4 same invoice, 2 re-keyed under a new invoice number, 2 paid 9-12 days later (outside the 7-day window) |
| invoice_po_mismatch | 8 | invoice 8-35% above the PO |
| segregation_of_duties | 8 | a manager created and approved |
| approval_limit_breach | 8 | approver's limit below the amount |
| off_hours_posting | 8 | weekend or 22:00-04:59 |
| ghost_vendor | 5 | recently created vendors paid with no PO or invoice |
| unrecorded_payment | 6 | no ledger entry |
| round_amount | 6 | 5,000-22,000 exact, no recurring pattern |
| split_payment | 10 | 5 invoices split in two to stay under a manager's limit; one is slow (parts 9-12 days apart) |
| bank_change_before_payment | 10 | 6 planted bank changes, plus other payments to the same vendor that fall in the 3-day window |
| approval_log_mismatch | 10 | 5 approvals missing from the log, 5 where the log shows someone else |
| approval_after_payment | 6 | approval logged 1-5 days after payment |
| employee_vendor_match | 3 | new vendor, paid 1-3 times on its own POs, whose bank account is an employee's |

## Hard negatives (legitimate, not labelled)

| Case | Count | Why it is tricky |
|---|---|---|
| Monthly rent, exact 12,000.00 | 12 | round and repeating, so it must not be flagged as a round-sum payment |
| Genuine repeat orders | 5 pairs | same vendor and amount within days, each on its own PO and invoice. The duplicate rule still flags them (`same_amount`), but at medium severity, so they are not queued for review. If the two invoices happen to share a date (about 1 pair in 10-50), the match stays high and a reviewer should reject it |
| Instalments | 6 invoices | one invoice paid in 2-3 parts, approved by someone whose limit covers the total, so not a split-payment breach |
| Month-end weekend postings | 8 | the rule sees an out-of-hours posting, but Finance does this at close |
| Delegated approvals | 8 | the log shows a different approver, with documented delegation |
| Legitimate bank changes | 10 | no payment follows within 3 days |
| Invoice variance | ~8% of invoices | 3-4% over the PO, within the 5% tolerance |
| Late-evening logins by Finance | 15 | background noise |

## Current detection results (seed 42, `python evaluate.py`)

Overall precision 0.87 and recall 0.96. Duplicate payments: precision 0.55,
recall 0.75. Off-hours postings: precision 0.50. Split payments: recall 0.80.
Every other rule scores 1.00 / 1.00. The false positives and misses are
intentional: they are what the human review step and the evaluation chapter are
about.

## Policy documents

`policies/company_policies.md` is the procure-to-pay control policy the compliance
agent cites. Each clause names the rule it tests. Its embeddings
(`BAAI/bge-small-en-v1.5`, 384 dimensions) live in a local Chroma index at
`backend/data/chroma`, not in Postgres.
Ingest with `cd backend && uv run python -m app.agents.compliance`.

| Rule | Policy clause |
|---|---|
| ghost_vendor | 2.1, 2.2, 2.3, 3.1 |
| invoice_po_mismatch | 4.1, 4.2, 4.3 |
| approval_limit_breach | 5.1, 5.2, 5.3 |
| segregation_of_duties | 5.4, 5.5 |
| duplicate_payment | 4.4, 6.1, 6.2, 6.3, 6.4 |
| unrecorded_payment | 7.1, 7.2, 7.4 |
| off_hours_posting | 8.1, 8.2, 8.3 |

## Leakage controls

Payments and journal entries are renumbered chronologically after planting, so
IDs reveal nothing. Label notes contain no record IDs. `labels.csv` is ignored
by the upload endpoint.

## Scaling

`--pos 5000` gives about 40,000 rows. `--seed` changes everything. The number of planted anomalies
and hard negatives is fixed, so a larger `--pos` dilutes them. Add `--scale N` to multiply them too
and keep their density: `--pos 6000 --scale 10 --hard` is ten times the 600-PO baseline (37,811 rows,
840 labels). `evaluate.py` takes the same flags. To make the
task harder, add anomaly types to `generate.py`, register a rule in
`backend/app/rules/financial.py`, and re-run `evaluate.py`.

## Data-creation agent

`data_gen/create_dataset.py` turns a plain-English request into a dataset:

```
cd backend
uv run python ../data_gen/create_dataset.py "realistic data, 800 purchase orders, no ghost vendors" --out ../data_gen/out
```

A LangGraph workflow, `interpret -> generate -> verify`. The LLM (`LLM_MODEL`) only fills in a
spec: size, anomaly counts, which hard negatives. The spec is clamped (100-5,000 POs, at most 50
per kind, unknown names dropped, counts scaled to fit the size), then the seeded generator writes
every row and label. Without an LLM, or on error, a keyword parser reads the size and whether the
request asks for hard or realistic data. `verify` checks that everything asked for was planted, that
note text carries no record IDs, that labelled IDs are spread out, and prints precision and recall.
It also writes `spec.json` and `evaluation.json` beside the CSVs. `--seed` fixes the seed.
