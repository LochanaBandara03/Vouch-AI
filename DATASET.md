# Synthetic dataset

`generate.py` builds one fictional company's year of procure-to-pay activity,
plants known problems, and writes an answer key. Default size (`--pos 1500`,
seed 42): about 13,500 rows across seven tables.

## Tables

| File | Rows | Columns |
|---|---|---|
| employees | 25 | employee_id, name, department, role, approval_limit |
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

## Hard negatives (legitimate, not labelled)

| Case | Count | Why it is tricky |
|---|---|---|
| Monthly rent, exact 12,000.00 | 12 | round and repeating, so it must not be flagged as a round-sum payment |
| Genuine repeat orders | 5 pairs | same vendor and amount within days on different invoices, so the duplicate rule flags them as possible duplicates and reviewers should reject them |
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

`policies/company_policies.md` is a numbered policy document that every rule
maps to. It is the input for the final-phase RAG step (embed into
`policy_chunks`, then cite the clause each finding breaks).

| Rule | Policy clause |
|---|---|
| approval_limit_breach | 2.1, 2.2, 2.3 |
| split_payment | 2.3, 2.4 |
| segregation_of_duties | 3.1 |
| invoice_po_mismatch | 4.1, 4.2 |
| duplicate_payment | 4.3, 4.4 |
| round_amount | 4.5 |
| ghost_vendor | 5.1 |
| bank_change_before_payment | 5.2, 5.3 |
| unrecorded_payment | 6.1 |
| off_hours_posting | 6.2 |
| approval_after_payment | 7.2 |
| approval_log_mismatch | 7.3, 2.5 |

## Leakage controls

Payments and journal entries are renumbered chronologically after planting, so
IDs reveal nothing. Label notes contain no record IDs. `labels.csv` is ignored
by the upload endpoint.

## Scaling

`--pos 5000` gives about 40,000 rows. `--seed` changes everything. To make the
task harder, add anomaly types to `generate.py`, register a rule in
`backend/app/rules/financial.py`, and re-run `evaluate.py`.
