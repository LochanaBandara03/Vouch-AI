# Procure-to-Pay Control Policy

Version 2.0 · Owner: Finance Controller · Reviewed annually

This policy sets the controls that govern how the company buys goods and services, records the
resulting invoices, approves them and pays the vendors. The audit rules test these controls. Each
clause that a rule tests names that rule on its own line, so the compliance agent can cite the
clause against a finding. Clauses with no rule line give context and are not cited.

## 1. Purpose, scope and governance

### 1.1 Purpose
The purpose of this policy is to make sure every payment is for goods or services the company actually
received, is correctly approved, is recorded in the general ledger and cannot be paid twice. It also
protects the company against error, fraud and loss, and gives auditors a clear standard to test against.

### 1.2 Scope
The policy covers vendor records, purchase orders, receipts, invoices, payments, journal entries and the
approval of each. It applies to every employee, contractor and temporary worker who creates, approves,
pays or records these items, and to every system that holds them. It applies to all legal entities and
all payment methods.

### 1.3 Definitions
A payment is any transfer of company funds to a vendor, whatever the method. An approver is a person
authorised under this policy to approve a payment up to a stated limit. A control failure is any
departure from this policy that is not covered by a recorded exception. A business day is a day from
Monday to Friday that is not a public holiday.

### 1.4 Roles
Clerks and managers create purchase orders and payments. Managers, directors and the Chief Financial
Officer (CFO) approve them within their approval limits. Purchasing maintains vendor records. Accounts
Payable runs payments and posts journal entries. The Finance Controller owns this policy. Internal Audit
tests compliance and reports to the audit committee.

### 1.5 Policy ownership
The Finance Controller owns this policy and reviews it every year. Any change to a threshold or a limit in
this policy is approved by the CFO and takes effect on the date the change is recorded in the policy
version history.

### 1.6 Compliance with law and contracts
This policy sits below applicable law, tax rules and the company's contracts. Where the law or a contract
sets a stricter control than this policy, the stricter control applies. Employees raise any conflict with
the Finance Controller.

### 1.7 Interpretation
A clause is read together with the clauses around it. Where this policy names a threshold, a payment at
the threshold is treated as within it, and a payment above it is treated as over it. Questions of
interpretation are decided by the Finance Controller and recorded.

### 1.8 Training and awareness
Every employee with a role in this policy completes training on it when they join and again each year.
Managers confirm in writing each year that their teams have read it. Training records are kept by Human
Resources.

## 2. Vendor master

### 2.1 Vendor onboarding
A vendor must exist in the vendor master before the company releases its first payment. Purchasing creates
each vendor record after checking the vendor's registration and tax details. No payment is released to a
vendor that has not been through onboarding.
Rules: ghost_vendor

### 2.2 Vendor due diligence
Before a vendor is created, Purchasing confirms that the business exists, has a registered address and tax
number, and is not on a sanctions or debarment list. The evidence is attached to the vendor record. A
vendor that cannot be verified is not created.
Rules: ghost_vendor

### 2.3 Separation of vendor maintenance
Only the purchasing function creates or changes vendor records. A person who creates or approves payments
must not also create or change a vendor record. This keeps one person from inventing a vendor and paying
it.
Rules: ghost_vendor

### 2.4 Purchase order on record
Each vendor paid must have at least one purchase order on record. A vendor with payments and no purchase
order is treated as a possible ghost vendor until Purchasing confirms a contract basis in writing.
Rules: ghost_vendor

### 2.5 Investigating a vendor with no orders
When a payment goes to a vendor with no purchase order, Accounts Payable holds the payment and asks
Purchasing for the contract, the order and the proof of delivery. If none can be produced, the payment is
reported to the Finance Controller as a possible fictitious vendor, and the vendor is blocked until the
matter is closed.
Rules: ghost_vendor

### 2.6 One record per vendor
Each vendor has one master record. Purchasing searches for an existing record before creating a new one,
and merges any duplicate records it finds during the monthly vendor review. Two records for one vendor
make duplicate payments easy to miss.

### 2.7 Dormant vendors
A vendor with no purchase order or payment for 12 months is set to inactive. Reactivating a vendor needs
the same checks as onboarding. Payments to an inactive vendor are blocked in the system.
Rules: ghost_vendor

### 2.8 One-time vendors
A vendor used once is created as a one-time vendor and carries the same checks as any other. One-time
vendors are listed in the monthly vendor review, and Purchasing confirms that none has been paid a second
time without a new check.
Rules: ghost_vendor

### 2.9 Changes to bank details
Vendor bank details are changed only on written instruction from the vendor, verified by a call to a number
already held on file. Accounts Payable never changes bank details on its own. No payment is released to a
vendor within 3 days after its bank details change, until the change is confirmed again with the vendor.
Rules: bank_change_before_payment

### 2.10 Confirming a bank change
After a bank detail change, Purchasing confirms the new details by calling the vendor on a number that was
on file before the change. A number or an address given in the change request itself is not used. The
caller records the date, the time and the name of the person spoken to.
Rules: bank_change_before_payment

### 2.11 Payments soon after a bank change
A payment that falls due within 3 days of a bank detail change waits until the change is confirmed. If the
payment is urgent, a director approves its release in writing and records why the wait could not be kept.
A payment released inside the window with no confirmation is a possible diversion of funds and is reported
to the Finance Controller.
Rules: bank_change_before_payment

### 2.12 Periodic vendor review
Purchasing reviews the vendor master every month. The review covers new vendors, vendors with changed bank
details, inactive vendors and vendors that share a bank account or an address with another vendor or with
an employee. Findings are recorded and followed up.
Rules: employee_vendor_match

### 2.13 Conflicts of interest
An employee declares any financial interest in, or family relationship with, a vendor before taking part in
choosing, approving or paying it. A declared interest keeps the employee out of those decisions. A vendor
whose bank account is also an employee's is blocked, and its payments are reported to the Finance Controller
as a possible conflict of interest or fictitious vendor until the link is explained in writing.
Rules: employee_vendor_match

## 3. Purchase orders

### 3.1 Purchase order before commitment
A purchase order is issued before the company commits to buy any goods or services. The purchase order
states the vendor, the item or service, the quantity, the price and the delivery date. Buying first and
raising the order afterwards is not permitted.
Rules: ghost_vendor

### 3.2 Purchase order content
Each purchase order has a unique number and names its requester, its approver and its cost centre. It
quotes prices that match the agreed quotation or contract. An order with free-text lines and no price is
returned to the requester.

### 3.3 Purchase order approval
A purchase order is approved by a person whose approval limit covers its total value. The approval is
recorded on the purchase order before the order is sent to the vendor. A requester does not approve their
own order.

### 3.4 Emergency purchases
In an emergency a purchase may go ahead before the order is approved. The requester raises the order within
one business day, a director approves it, and the reason is written on it. Emergency purchases are listed
in the monthly review.
Rules: ghost_vendor

### 3.5 Quotations and tendering
Purchases above 10,000 need at least three written quotations unless Purchasing records why fewer apply.
Purchases above 100,000 go to tender. The choice of vendor and the reason are kept with the order.

### 3.6 Blanket and recurring orders
A blanket order sets a ceiling and a period. Each call-off is checked against the ceiling, and the order
closes when the period ends or the ceiling is reached. Recurring charges, such as rent, are held on a
standing order that Purchasing reviews every year.

### 3.7 Goods and services receipt
A receiving employee confirms each delivery or completed service against the purchase order. Partial
deliveries are recorded as partial receipts, so each invoice can be matched to what was received. The
receiver is not the person who approved the order.

### 3.8 Changes to an order
A change to the price, quantity or vendor of an issued order needs the same approval as a new order. The
change is recorded on the order and the vendor is told in writing.

## 4. Invoices

### 4.1 Registering invoices
Accounts Payable registers each invoice on the day it is received, with the vendor's invoice number, date
and total. An invoice is registered once. An invoice that is not registered is not paid.

### 4.2 Three-way match
Before payment, each invoice is matched to its purchase order and to the record of receipt. The vendor, the
item or service and the unit price on all three must agree.
Rules: invoice_po_mismatch

### 4.3 Tolerance of 5 percent
An invoice total may differ from its purchase order total by up to 5 percent. Variances within the
tolerance are accepted without comment, and the difference is posted to the price variance account.
Rules: invoice_po_mismatch

### 4.4 Variance above tolerance
An invoice that differs from its purchase order by more than 5 percent goes back to Purchasing for
re-approval before any payment is released. Purchasing records the reason for the variance, and the
approval is made by a person whose limit covers the invoice total.
Rules: invoice_po_mismatch

### 4.5 Price increases
A vendor that raises a price after the order was placed must send a written request. Purchasing agrees the
new price and amends the order first. An invoice at a higher price than its order is not paid just because
the vendor says the price rose.
Rules: invoice_po_mismatch

### 4.6 Invoices with no order
An invoice with no purchase order is returned to the vendor, or held until Purchasing raises a
retrospective order with director approval. It is not paid on the strength of the invoice alone.
Rules: invoice_po_mismatch

### 4.7 Invoice numbers
Accounts Payable checks each invoice number against the vendor's earlier invoices. The same invoice number
from the same vendor is never paid twice.
Rules: duplicate_payment

### 4.8 Re-keyed invoice numbers
Duplicates often arrive under a changed number: leading zeros added or removed, dashes or spaces inserted,
letters in a different case. Accounts Payable compares invoice numbers after removing these differences,
together with the vendor and the amount, before the invoice is accepted.
Rules: duplicate_payment

### 4.9 Credit notes
A credit note is registered against the invoice it corrects and approved like an invoice. A vendor refund
that has not been matched to a credit note is reported to the Finance Controller.

### 4.10 Round-sum invoices
An invoice or payment for an exact round sum of 5,000 or more, such as 12,000.00, is unusual for goods or
services priced per unit. Accounts Payable asks Purchasing to confirm the basis of the amount before
release. A fixed recurring charge, such as rent paid every month, is not a round-sum exception.
Rules: round_amount

### 4.11 Evidence for round sums
A round-sum payment is supported by the contract, the quotation or the milestone schedule that sets the
amount. Where no document supports it, the payment is reported to the Finance Controller as a possible
estimate, advance or invented invoice.
Rules: round_amount

### 4.12 Payment terms
Accounts Payable pays each invoice on the due date stated in its payment terms. Early payment needs the
approval of the CFO and a discount that is worth taking.

## 5. Payment approval

### 5.1 Approval limits
Each approver can approve payments up to a fixed limit. Clerks may approve up to 5,000. Managers may
approve up to 25,000. Directors may approve up to 100,000. The CFO may approve up to 500,000. Any payment
above 500,000 needs the approval of the board.
Rules: approval_limit_breach

### 5.2 Approval within the limit
An approver must not approve a payment above their own limit. If the amount is above the limit, the
payment goes to the next approver whose limit covers the full amount.
Rules: approval_limit_breach

### 5.3 The limit applies to the whole payment
The approver's limit is tested against the full payment amount, not against any part of it. A payment that
is above a limit is not approved by an approver whose limit it exceeds, even where the approver says the
excess is small.
Rules: approval_limit_breach

### 5.4 Limit changes
An approver's limit is set when they are appointed and changed only by the CFO. A change is recorded with
its date and reason. A limit raised for a single payment is a temporary limit and is dealt with under the
rules for delegation.
Rules: approval_limit_breach

### 5.5 No splitting
A payment is never divided into smaller payments to keep each one under an approval limit. Where an invoice
is paid in instalments, the approver's limit must cover the full invoice total.
Rules: approval_limit_breach, split_payment

### 5.6 Recognising split payments
Several payments to one vendor, against one invoice, signed by one approver within 7 days, are treated as
one payment when their total exceeds that approver's limit. The total is sent to an approver whose limit
covers it.
Rules: split_payment

### 5.7 Instalments
A genuine instalment plan is agreed in writing before the first instalment. It names the invoice, the
number and size of the instalments and the approver whose limit covers the total. An instalment without a
prior plan is a possible split.
Rules: split_payment

### 5.8 Reporting split payments
Accounts Payable reports to Internal Audit any pattern of payments that keep just under an approval limit.
A pattern that repeats for the same vendor or the same approver is a control failure.
Rules: split_payment

### 5.9 Who creates and who approves
Clerks and managers create payments. Only managers, directors and the CFO approve them. A clerk cannot
approve a payment.
Rules: segregation_of_duties

### 5.10 Creator and approver are different people
The person who creates a payment must not approve it. Creation and approval are separate roles held by
different people, so no single person can both initiate and authorise a payment.
Rules: segregation_of_duties

### 5.11 No override of segregation
No approval limit, seniority or urgency allows a person to approve a payment they created. If no other
approver is available, the payment waits. A director may not approve a payment they created, and the CFO's
own payments are approved by the board.
Rules: segregation_of_duties

### 5.12 Approval before release
A payment is released only after it has been approved. An approval recorded after the payment date is a
control failure and is reported to Internal Audit.
Rules: approval_after_payment

### 5.13 Retrospective approval
Approving a payment after it has been paid does not make it compliant. The approval is recorded with its
real date, the payment is reported as a control failure, and the approver confirms in writing that the
payment was for goods or services actually received.
Rules: approval_after_payment

### 5.14 Release of payments
Accounts Payable releases a payment only when the system shows an approval dated on or before the release.
Bank files that contain payments with no approval are not sent.
Rules: approval_after_payment

### 5.15 Approval recorded in the system log
Every payment approval is recorded in the system activity log under the approver's own user. An approval
made on behalf of another person is logged under the delegate and states who delegated it. A payment with
no logged approval, or one logged under a different person without a stated delegation, is reported to
Internal Audit.
Rules: approval_log_mismatch

### 5.16 Delegation of approval
An approver who is absent may delegate in writing to another approver whose limit covers the payment. The
delegation names the person, the period and the limit, and is recorded before the delegate approves
anything. A delegate approves under their own user and never under the user of the person who delegated.
Rules: approval_log_mismatch

### 5.17 Shared credentials
No one shares a password or a login. An approval made under another person's user is treated as a forged
approval, whatever the other person's consent, and is reported to Internal Audit at once.
Rules: approval_log_mismatch

### 5.18 Log integrity
The system activity log cannot be edited by the people it records. Internal Audit compares the approvals
named on payments with the activity log each quarter, and reports any payment whose recorded approver
differs from the person in the log.
Rules: approval_log_mismatch

## 6. Payment execution and duplicate payments

### 6.1 Duplicate check
A payment to the same vendor for the same amount within 7 days of an earlier payment is a possible
duplicate. Accounts Payable checks it before the payment is released.
Rules: duplicate_payment

### 6.2 Invoice paid more than once
An invoice is paid in full once. Accounts Payable checks the total already paid against the invoice before
each payment, and a payment that takes the total above the invoice amount is stopped, whatever the time
since the earlier payment.
Rules: duplicate_payment

### 6.3 Hold until confirmed
A possible duplicate stays on hold until a reviewer confirms that it is a genuine second payment. Held
payments are not released to the bank.
Rules: duplicate_payment

### 6.4 Genuine repeat orders
A repeat purchase from the same vendor for the same amount is genuine only when it has its own purchase
order. The purchase order number is recorded on the payment, so the reviewer can confirm the repeat.
Rules: duplicate_payment

### 6.5 Recovery of duplicates
A confirmed duplicate payment is recovered from the vendor by credit note or refund. The recovery is
recorded against the original payment until it is cleared, and the vendor's next payments are set off
against it if it is not repaid within 30 days.
Rules: duplicate_payment

### 6.6 Vendor statement reconciliation
Accounts Payable reconciles the statements of the 20 largest vendors every quarter. Payments that the
vendor shows once and the company shows twice are investigated and recovered.
Rules: duplicate_payment

### 6.7 Payment run controls
Each payment run is reviewed by a second person before the bank file is sent. The reviewer checks the
payee, the amount and the payment date against the approved payment list.

### 6.8 Urgent and manual payments
Urgent payments outside the normal run, such as manual transfers, carry the same approval as any other
payment, and are listed with their reasons for the Finance Controller each week. Urgency is never a reason
to skip the duplicate check.
Rules: duplicate_payment

### 6.9 Bank file security
The bank file is created from the approved payment list and is not edited by hand. Access to send a bank
file is limited to named Accounts Payable staff, and each file is logged.

### 6.10 Payment methods
Payments are made by bank transfer. Cash and personal cards are not used for vendor payments. A cheque
needs two signatures and is logged when it is written and when it clears.

## 7. General ledger

### 7.1 Journal entry for every payment
Each released payment has a matching journal entry in the general ledger, posted on the day the payment is
made. A payment without a journal entry is an unrecorded payment and must be investigated.
Rules: unrecorded_payment

### 7.2 Monthly reconciliation
Accounts Payable reconciles payments to journal entries every month. Each difference is cleared or
explained before the month-end close.
Rules: unrecorded_payment

### 7.3 Bank reconciliation
The bank statement is reconciled to the ledger every month by someone who does not release payments. Money
that left the bank with no ledger entry is reported to the Finance Controller as an unrecorded payment.
Rules: unrecorded_payment

### 7.4 Manual journal entries
A manual journal entry needs a supporting document and the approval of a manager who did not prepare it.
Manual entries are listed in the monthly close pack.

### 7.5 Clearing differences
Any payment that is missing from the ledger is posted in the current period with a note explaining the
delay. The note is reviewed by the Finance Controller.
Rules: unrecorded_payment

### 7.6 Completeness of the ledger
The Finance Controller confirms every month that every payment run in the bank file has a posted entry for
each payment in it. A gap is reported before the month is closed and its cause is fixed, so the ledger does
not understate what the company has paid.
Rules: unrecorded_payment

### 7.7 Period cut-off
Entries are posted in the period in which the payment is made. An entry posted in a later period carries a
note that explains the delay, and the Finance Controller reviews all entries moved between periods.

## 8. Posting times

### 8.1 Business-hours postings
Journal entries are posted on business days, Monday to Friday, between 05:00 and 21:59. A posting on a
Saturday or Sunday, or between 22:00 and 04:59 on any day, is outside business hours.
Rules: off_hours_posting

### 8.2 Month-end close exceptions
Month-end close work may be posted outside business hours. Each such posting cites the close checklist line
it supports and carries the approval of the finance manager, recorded before the posting date.
Rules: off_hours_posting

### 8.3 Emergency postings
An emergency posting outside business hours is approved by a director at the time it is made. The approval
and the reason are recorded, and Internal Audit reviews the posting within one business day.
Rules: off_hours_posting

### 8.4 Unexplained out-of-hours postings
An out-of-hours posting that is not covered by the close checklist or an emergency approval is reported to
the Finance Controller. The poster explains it in writing, and the Finance Controller decides whether it is
a control failure.
Rules: off_hours_posting

### 8.5 System access review
Access to the ledger outside business hours is reviewed each month. Internal Audit compares the access log
with the postings and reports any access that has no matching business reason.
Rules: off_hours_posting

## 9. Systems and access

### 9.1 Access by role
System access follows the roles in this policy. A user has only the access that their role needs, and no
user has both create and approve rights on payments. Access is granted by the system owner and recorded.

### 9.2 Starters, movers and leavers
Access is granted when a person starts, changed when they move and removed on their last day. Human
Resources tells the system owners of each change on the day it takes effect.

### 9.3 Review of access
System owners review access to the ledger and the payment system every quarter. Users who hold both
create and approve rights on payments are removed from one of them at once.
Rules: segregation_of_duties

### 9.4 Administrator access
Administrators do not create or approve payments. Their actions are logged, and the log is reviewed by
Internal Audit.

## 10. Fraud and reporting

### 10.1 Zero tolerance
The company does not tolerate fraud in any form. Any person who commits, helps with or hides fraud faces
disciplinary action and, where the law allows, a report to the authorities.

### 10.2 Reporting concerns
An employee who suspects a control failure or a fraud tells the Finance Controller, Internal Audit or the
confidential line. The report may be made without giving a name. Nobody suffers a penalty for a report made
in good faith.

### 10.3 Red flags
Common warning signs include a vendor with no orders, payments just under a limit, invoices for round sums,
an approver who is also the creator, changes to bank details just before a payment, and postings at night
or at weekends. Employees report these when they see them.

### 10.4 Unusual payments
A payment that differs markedly from the company's normal pattern is examined before the period closes.
Signs include an amount far above the vendor's usual amount or a large share of the approver's limit, a
payment soon after the vendor was created, and unusual timing. Internal Audit uses a statistical outlier
test on all payments to find them. An outlier is a reason to look, not proof of an error.
Rules: payment_outlier

### 10.5 Following up an unusual payment
The reviewer of an unusual payment checks that it has an approved order, a matching invoice, evidence of
delivery and an approver within their limit. If all are in order the outcome is recorded with the reason.
If any is missing the payment is treated as a control exception under 11.1 and escalated under 11.4.
Rules: payment_outlier

### 10.6 Tests of the whole payment population
Internal Audit also tests the payment population as a whole, for example the leading digits of amounts
against Benford's law. Such a test points to a population that may contain invented or altered amounts;
it does not identify any single payment, so its result is reported as a whole and followed up by
sampling.

## 11. Monitoring and records

### 11.1 Exceptions
Every exception to this policy is written down with its reason, the approver and the expiry date. An
exception without an approver is not valid.

### 11.2 Records retention
Purchase orders, invoices, approvals and payment records are kept for seven years, in a form that can be
retrieved for an audit.

### 11.3 Internal audit monitoring
Internal Audit runs the controls in this policy against the full ledger each quarter. It reports the
results to the CFO and the audit committee.

### 11.4 Escalation
A confirmed control failure is reported to the Finance Controller within one business day. Recovery of the
loss and the fix for the cause are tracked until both are closed.

### 11.5 Disciplinary action
A breach of this policy may lead to disciplinary action, up to dismissal. A manager who knowingly allows a
breach is also in breach.

### 11.6 Policy review
The Finance Controller reviews this policy each year against audit findings, changes in the business and
changes in the law. The CFO approves each new version, and the version history records what changed.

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
