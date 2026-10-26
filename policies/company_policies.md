# Procure-to-Pay Control Policy

Version 1.0 · Owner: Finance Controller · Reviewed annually

This policy sets the controls that govern how the company buys goods and services, records
the resulting invoices, approves them and pays the vendors. The audit rules test these
controls. Each clause that a rule tests names that rule on its own line, so the compliance
agent can cite the clause against a finding.

## 1. Purpose, scope and roles

### 1.1 Purpose
The purpose of this policy is to make sure every payment is for goods or services the company
actually received, is correctly approved, is recorded in the general ledger and cannot be paid
twice.

### 1.2 Scope
The policy covers vendor records, purchase orders, invoices, payments, journal entries and the
approval of each. It applies to every employee who creates, approves, pays or records these
items, and to every system that holds them.

### 1.3 Roles
Clerks and managers create purchase orders and payments. Managers, directors and the Chief
Financial Officer (CFO) approve them within their approval limits. Purchasing maintains vendor
records. Accounts Payable runs payments and journal entries. Internal Audit tests compliance.

### 1.4 Policy ownership
The Finance Controller owns this policy and reviews it every year. Any change to a threshold in
this policy is approved by the CFO and takes effect on the date the change is recorded.

## 2. Vendor master

### 2.1 Vendor onboarding
A vendor must exist in the vendor master before the company releases its first payment. Purchasing
creates each vendor record after checking the vendor's registration and tax details.
Rules: ghost_vendor

### 2.2 Separation of vendor maintenance
Only the purchasing function creates or changes vendor records. A person who creates or approves
payments must not also create or change a vendor record.
Rules: ghost_vendor

### 2.3 Purchase order on record
Each vendor paid must have at least one purchase order on record. A vendor with payments and no
purchase order is treated as a possible ghost vendor until purchasing confirms a contract basis.
Rules: ghost_vendor

### 2.4 One record per vendor
Each vendor has one master record. Purchasing searches for an existing record before creating a
new one, and merges any duplicate records it finds during the monthly vendor review.

### 2.5 Changes to bank details
Vendor bank details are changed only on written instruction from the vendor, verified by a call to
a number already held on file. Accounts Payable never changes bank details on its own. No payment is
released to a vendor within 3 days after its bank details change, until the change is confirmed again.
Rules: bank_change_before_payment

## 3. Purchase orders

### 3.1 Purchase order before commitment
A purchase order is issued before the company commits to buy any goods or services. The purchase
order states the vendor, the item or service, the quantity, the price and the delivery
date.
Rules: ghost_vendor

### 3.2 Purchase order approval
A purchase order is approved by a person whose approval limit covers its total value. The
approval is recorded on the purchase order before the order is sent to the vendor.

### 3.3 Goods and services receipt
A receiving employee confirms each delivery or completed service against the purchase order.
Partial deliveries are recorded as partial receipts, so each invoice can be matched to what was
received.

## 4. Invoices

### 4.1 Three-way match
Before payment, each invoice is matched to its purchase order and to the record of receipt. The
vendor, the item or service and the unit price on all three must agree.
Rules: invoice_po_mismatch

### 4.2 Tolerance of 5 percent
An invoice total may differ from its purchase order total by up to 5 percent. Variances within
the tolerance are accepted without comment.
Rules: invoice_po_mismatch

### 4.3 Variance above tolerance
An invoice that differs from its purchase order by more than 5 percent goes back to purchasing
for re-approval before any payment is released. Purchasing records the reason for the variance.
Rules: invoice_po_mismatch

### 4.4 Invoice numbers
Accounts Payable checks each invoice number against the vendor's earlier invoices. The same
invoice number from the same vendor is never paid twice.
Rules: duplicate_payment

### 4.5 Payment terms
Accounts Payable pays each invoice on the due date stated in its payment terms. Early payment needs
the approval of the CFO.

### 4.6 Round-sum invoices
An invoice or payment for an exact round sum of 5,000 or more, such as 12,000.00, is unusual for goods
or services priced per unit. Accounts Payable asks purchasing to confirm the basis of the amount before
release. A fixed recurring charge, such as rent paid every month, is not a round-sum exception.
Rules: round_amount

## 5. Payment approval

### 5.1 Approval limits
Each approver can approve payments up to a fixed limit. Clerks may approve up to 5,000. Managers
may approve up to 25,000. Directors may approve up to 100,000. The CFO may approve up to 500,000.
Any payment above 500,000 needs the approval of the board.
Rules: approval_limit_breach

### 5.2 No splitting
A payment is never divided into smaller payments to keep each one under an approval limit.
Where an invoice is paid in instalments, the approver's limit must cover the full invoice total.
Rules: approval_limit_breach, split_payment

### 5.3 Approval within the limit
An approver must not approve a payment above their own limit. If the amount is above the limit, the
payment goes to the next approver whose limit covers the full amount.
Rules: approval_limit_breach

### 5.4 Who creates and who approves
Clerks and managers create payments. Only managers, directors and the CFO approve them. A clerk
cannot approve a payment.
Rules: segregation_of_duties

### 5.5 Creator and approver are different people
The person who creates a payment must not approve it. Creation and approval are separate roles held
by different people, so no single person can both initiate and authorise a payment.
Rules: segregation_of_duties

### 5.6 Approval before release
A payment is released only after it has been approved. An approval recorded after the payment date is
a control failure and is reported to Internal Audit.
Rules: approval_after_payment

### 5.7 Approval recorded in the system log
Every payment approval is recorded in the system activity log under the approver's own user. An approval
made on behalf of another person is logged under the delegate and states who delegated it. A payment with no
logged approval, or one logged under a different person without a stated delegation, is reported to Internal
Audit.
Rules: approval_log_mismatch

## 6. Duplicate payments

### 6.1 Duplicate check
A payment to the same vendor for the same amount within 7 days of an earlier payment is a possible
duplicate. Accounts Payable checks it before the payment is released.
Rules: duplicate_payment

### 6.2 Hold until confirmed
A possible duplicate stays on hold until a reviewer confirms that it is a genuine second payment.
Held payments are not released to the bank.
Rules: duplicate_payment

### 6.3 Genuine repeat orders
A repeat purchase from the same vendor for the same amount is genuine only when it has its own purchase
order. The purchase order number is recorded on the payment, so the reviewer can confirm the repeat.
Rules: duplicate_payment

### 6.4 Recovery of duplicates
A confirmed duplicate payment is recovered from the vendor by credit note or refund. The recovery is
recorded against the original payment until it is cleared.
Rules: duplicate_payment

### 6.5 Payment run controls
Each payment run is reviewed by a second person before the bank file is sent. The reviewer checks the
payee, the amount and the payment date against the approved payment list.

## 7. General ledger

### 7.1 Journal entry for every payment
Each released payment has a matching journal entry in the general ledger, posted on the day the
payment is made. A payment without a journal entry is an unrecorded payment and must be investigated.
Rules: unrecorded_payment

### 7.2 Monthly reconciliation
Accounts Payable reconciles payments to journal entries every month. Each difference is cleared or
explained before the month-end close.
Rules: unrecorded_payment

### 7.3 Manual journal entries
A manual journal entry needs a supporting document and the approval of a manager who did not prepare
it. Manual entries are listed in the monthly close pack.

### 7.4 Clearing differences
Any payment that is missing from the ledger is posted in the current period with a note explaining the
delay. The note is reviewed by the Finance Controller.
Rules: unrecorded_payment

## 8. Posting times

### 8.1 Business-hours postings
Journal entries are posted on business days, Monday to Friday, between 05:00 and 21:59. A posting on a
Saturday or Sunday, or between 22:00 and 04:59 on any day, is outside business hours.
Rules: off_hours_posting

### 8.2 Month-end close exceptions
Month-end close work may be posted outside business hours. Each such posting cites the close checklist
line it supports and carries the approval of the finance manager, recorded before the posting date.
Rules: off_hours_posting

### 8.3 Emergency postings
An emergency posting outside business hours is approved by a director at the time it is made. The
approval and the reason are recorded, and Internal Audit reviews the posting within one business day.
Rules: off_hours_posting

### 8.4 System access review
Access to the ledger outside business hours is reviewed each month. Internal Audit compares the access log
with the postings and reports any access that has no matching business reason.

## 9. Monitoring and records

### 9.1 Exceptions
Every exception to this policy is written down with its reason, the approver and the expiry date. An
exception without an approver is not valid.

### 9.2 Records retention
Purchase orders, invoices, approvals and payment records are kept for seven years, in a form that can be
retrieved for an audit.

### 9.3 Internal audit monitoring
Internal Audit runs the controls in this policy against the full ledger each quarter. It reports the
results to the CFO and the audit committee.

### 9.4 Escalation
A confirmed control failure is reported to the Finance Controller within one business day. Recovery of the
loss and the fix for the cause are tracked until both are closed.

## Sources consulted

The clauses were written for this demo. They draw on the public references below, which are not part of
the indexed text:

- University accounts payable and vendor master policies, for example Oregon State University vendor
  maintenance (fa.oregonstate.edu) and Illinois Institute of Technology master vendor file
  (webmaster.iit.edu).
- Washington State Auditor's Office, "Paying vendors twice is a problem" (sao.wa.gov), on duplicate
  payments and limiting access to vendor master records.
- UT System internal audit reports on accounts payable (advancing.utsystem.edu), on monitoring duplicate
  payments and vendor master data.
- COSO Internal Control, Integrated Framework (2013), control activities and segregation of duties,
  summarised on finance.arizona.edu.
