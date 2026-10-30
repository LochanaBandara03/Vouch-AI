-- Detection columns: the vendor's own invoice number (re-keyed duplicate check) and an employee's
-- bank account (employee-vendor match). Both are optional on upload. Run once in the Supabase SQL
-- editor after 004. Safe to re-run. The backend selects these columns, so apply this before
-- deploying the matching backend.

alter table invoices  add column if not exists invoice_number text;
alter table employees add column if not exists bank_account   text;
