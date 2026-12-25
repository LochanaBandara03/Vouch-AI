-- Vouch AI schema. Run once in the Supabase SQL editor (or psql).

create extension if not exists vector;

create type app_role as enum ('admin', 'auditor', 'reviewer');

-- Identity -----------------------------------------------------------------

create table organizations (
  id         uuid primary key default gen_random_uuid(),
  name       text not null,
  created_at timestamptz not null default now()
);

create table profiles (
  id         uuid primary key references auth.users (id) on delete cascade,
  org_id     uuid not null references organizations (id),
  email      text,
  role       app_role not null default 'auditor',
  status     text not null default 'active' check (status in ('pending', 'active')),
  requested_role app_role,
  created_at timestamptz not null default now()
);

-- Every sign-up joins one demo organisation. The first user becomes admin, active.
-- Everyone else waits, pending, for an admin to approve them, with the role they picked in auth
-- metadata `requested_role` (auditor or reviewer, default auditor). 'admin' from metadata is ignored.
-- Keep in step with migrations/011_require_approval.sql.
create function handle_new_user() returns trigger
language plpgsql security definer set search_path = public as $$
declare
  org uuid;
  first_user boolean;
  requested text;
  chosen app_role;
begin
  select id into org from organizations order by created_at limit 1;
  if org is null then
    insert into organizations (name) values ('Demo Company') returning id into org;
  end if;
  select not exists (select 1 from profiles) into first_user;

  requested := new.raw_user_meta_data ->> 'requested_role';
  chosen := case when requested = 'reviewer' then 'reviewer' else 'auditor' end::app_role;

  if first_user then
    insert into profiles (id, org_id, email, role, status)
    values (new.id, org, new.email, 'admin', 'active');
  else
    insert into profiles (id, org_id, email, role, status, requested_role)
    values (new.id, org, new.email, chosen, 'pending', chosen);
  end if;
  return new;
end $$;

create trigger on_auth_user_created
  after insert on auth.users
  for each row execute function handle_new_user();

create function current_org() returns uuid
language sql stable security definer set search_path = public as $$
  select org_id from profiles where id = auth.uid() and status = 'active'
$$;

-- Datasets -----------------------------------------------------------------
-- Timestamps are `timestamp` (no zone) on purpose: they are company-local times
-- and the off-hours rule depends on local hours.

create table datasets (
  id         uuid primary key default gen_random_uuid(),
  org_id     uuid not null references organizations (id),
  name       text not null,
  row_counts jsonb not null default '{}',
  created_by uuid references profiles (id),
  created_at timestamptz not null default now()
);

create table employees (
  dataset_id     uuid not null references datasets (id) on delete cascade,
  org_id         uuid not null,
  employee_id    text not null,
  name           text,
  department     text,
  role           text,
  approval_limit numeric,
  bank_account   text,
  primary key (dataset_id, employee_id)
);

create table vendors (
  dataset_id   uuid not null references datasets (id) on delete cascade,
  org_id       uuid not null,
  vendor_id    text not null,
  name         text,
  country      text,
  bank_account text,
  created_at   timestamp,
  primary key (dataset_id, vendor_id)
);

create table purchase_orders (
  dataset_id uuid not null references datasets (id) on delete cascade,
  org_id     uuid not null,
  po_id      text not null,
  vendor_id  text,
  created_by text,
  amount     numeric,
  created_at timestamp,
  primary key (dataset_id, po_id)
);

create table invoices (
  dataset_id   uuid not null references datasets (id) on delete cascade,
  org_id       uuid not null,
  invoice_id   text not null,
  invoice_number text,           -- the vendor's own number, used to catch re-keyed duplicates
  po_id        text,
  vendor_id    text,
  amount       numeric,
  invoice_date date,
  primary key (dataset_id, invoice_id)
);

create table payments (
  dataset_id  uuid not null references datasets (id) on delete cascade,
  org_id      uuid not null,
  payment_id  text not null,
  invoice_id  text,
  vendor_id   text,
  amount      numeric,
  paid_at     timestamp,
  created_by  text,
  approved_by text,
  primary key (dataset_id, payment_id)
);

create table journal_entries (
  dataset_id uuid not null references datasets (id) on delete cascade,
  org_id     uuid not null,
  entry_id   text not null,
  payment_id text,
  account    text,
  debit      numeric,
  credit     numeric,
  posted_at  timestamp,
  posted_by  text,
  primary key (dataset_id, entry_id)
);

create table audit_logs (
  dataset_id  uuid not null references datasets (id) on delete cascade,
  org_id      uuid not null,
  log_id      text not null,
  ts          timestamp,
  user_id     text,
  action      text,
  entity_type text,
  entity_id   text,
  detail      text,
  primary key (dataset_id, log_id)
);

-- Audit work ---------------------------------------------------------------

create table audit_runs (
  id           uuid primary key default gen_random_uuid(),
  org_id       uuid not null references organizations (id),
  dataset_id   uuid not null references datasets (id) on delete cascade,
  status       text not null default 'queued' check (status in (
                 'queued', 'planning', 'detecting', 'awaiting_review',
                 'resuming', 'reporting', 'completed', 'failed')),
  current_step text,
  scope        text,
  plan         jsonb,
  summary      jsonb,
  report       text,
  error        text,
  created_by   uuid references profiles (id),
  created_at   timestamptz not null default now(),
  updated_at   timestamptz not null default now()
);


-- In-app notifications (keep in step with migrations/010_notifications.sql). Browser reads only its own rows.
create table notifications (
  id         uuid primary key default gen_random_uuid(),
  org_id     uuid not null references organizations (id),
  user_id    uuid not null references profiles (id) on delete cascade,
  kind       text not null check (kind in ('review_requested', 'review_nudged', 'review_done', 'run_completed')),
  run_id     uuid references audit_runs (id) on delete cascade,
  title      text not null,
  body       text,
  link       text,
  created_at timestamptz not null default now(),
  read_at    timestamptz
);
create index notifications_user_idx on notifications (user_id, created_at desc);
create index notifications_run_idx on notifications (run_id, kind, created_at desc);
create index notifications_unread_idx on notifications (user_id) where read_at is null;

-- Trained triage models. Saved inactive; an admin activates one (one active per org). API only, no browser policy.
create table risk_models (
  id           uuid primary key default gen_random_uuid(),
  org_id       uuid not null references organizations (id),
  artifact     jsonb not null,
  metrics      jsonb not null,
  feature_set  text,
  train_until  timestamptz,
  n_labels     int,
  n_rejected   int,
  beats_baseline boolean not null default false,
  is_active    boolean not null default false,
  created_at   timestamptz default now(),
  created_by   uuid references profiles (id),
  activated_at timestamptz,
  activated_by uuid references profiles (id)
);
create unique index risk_models_one_active_idx on risk_models (org_id) where is_active;

create table findings (
  id              uuid primary key default gen_random_uuid(),
  run_id          uuid not null references audit_runs (id) on delete cascade,
  org_id          uuid not null,
  rule_id         text not null,
  severity        text not null check (severity in ('high', 'medium', 'low')),
  record_type     text not null,
  record_id       text not null,
  evidence        jsonb not null default '{}',
  explanation     text,
  confidence      real not null default 1.0,
  requires_review boolean not null default false,
  status          text not null default 'open'
                  check (status in ('open', 'pending_review', 'approved', 'rejected', 'suppressed')),
  reviewed_by     uuid references profiles (id),
  reviewed_at     timestamptz,
  review_note     text,
  policy_refs     jsonb not null default '[]',
  risk_score      real not null default 0,
  risk_reasons    jsonb not null default '[]',
  triage_features jsonb not null default '{}',
  review_mode     text check (review_mode in ('single', 'bulk')),
  p_confirm       real,
  risk_model_id   uuid references risk_models (id),
  suppression_id  uuid                     -- which suppression hid it; no foreign key on purpose
);
create index findings_suppression_idx on findings (suppression_id) where suppression_id is not null;
create index findings_run_idx on findings (run_id);
create index findings_pending_idx on findings (org_id) where status = 'pending_review';
create index findings_queue_idx on findings (org_id, risk_score desc) where status = 'pending_review';
create index findings_model_queue_idx on findings (org_id, p_confirm desc nulls last) where status = 'pending_review';

-- Reviewer suppressions: a rule id plus a match key from a rejected finding. The detector saves later
-- findings with an equal key as status 'suppressed'. Keep in step with migrations/007_suppressions.sql.
create table suppressions (
  id         uuid primary key default gen_random_uuid(),
  org_id     uuid not null references organizations (id),
  rule_id    text not null,
  match      jsonb not null,
  reason     text,
  created_by uuid references profiles (id),
  created_at timestamptz default now()
);
create index suppressions_org_rule_idx on suppressions (org_id, rule_id);

-- Advisory evidence-and-challenge rows, one per high-risk finding (agents/challenge.py). The agents never
-- write to findings; this is advice for the reviewer. Keep in step with migrations/008_finding_challenges.sql.
create table finding_challenges (
  id             uuid primary key default gen_random_uuid(),
  finding_id     uuid not null unique references findings (id) on delete cascade,
  run_id         uuid not null references audit_runs (id) on delete cascade,
  org_id         uuid not null references organizations (id),
  rule_id        text not null,
  recommendation text not null check (recommendation in ('likely_true', 'likely_false_positive', 'unsure')),
  reasoning      text not null,
  evidence       jsonb not null default '{}',
  arguments      jsonb not null default '[]',
  mode           text not null check (mode in ('llm', 'rules')),
  model          text,
  guard          text,
  trace          jsonb not null default '{}',
  created_at     timestamptz not null default now()
);
create index finding_challenges_run_idx on finding_challenges (run_id);
create index finding_challenges_org_idx on finding_challenges (org_id);

-- Append-only trace of every agent action.
create table agent_steps (
  id         bigint generated always as identity primary key,
  run_id     uuid not null references audit_runs (id) on delete cascade,
  org_id     uuid not null,
  agent      text not null,
  action     text not null,
  detail     jsonb,
  created_at timestamptz not null default now()
);
create index agent_steps_run_idx on agent_steps (run_id, id);

-- Bills / OCR invoice import (keep in step with migrations/009_bill_import.sql)
create table bill_documents (
  id         uuid primary key default gen_random_uuid(),
  org_id     uuid not null references organizations (id),
  file_path  text not null,
  file_name  text not null,
  mime_type  text not null,
  size_bytes bigint not null,
  sha256     text not null,
  page_count int not null default 1,
  status     text not null default 'uploaded'
             check (status in ('uploaded', 'extracting', 'needs_review', 'confirmed', 'rejected', 'failed')),
  error      text,
  created_by uuid references profiles (id),
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  unique (org_id, sha256)
);
create index bill_documents_org_status_idx on bill_documents (org_id, status);

create table bill_extractions (
  id                uuid primary key default gen_random_uuid(),
  document_id       uuid not null references bill_documents (id) on delete cascade,
  org_id            uuid not null references organizations (id),
  extractor_version text not null,
  method            text not null check (method in ('text_layer', 'ocr', 'mixed')),
  llm_model         text,
  tokens            jsonb not null default '[]',
  proposed          jsonb not null default '{}',
  checks            jsonb not null default '[]',
  ms                int not null default 0,
  created_at        timestamptz not null default now()
);
create index bill_extractions_doc_idx on bill_extractions (document_id, created_at desc);

create table bills (
  id                  uuid primary key default gen_random_uuid(),
  document_id         uuid not null unique references bill_documents (id) on delete cascade,
  org_id              uuid not null references organizations (id),
  vendor_name         text,
  vendor_tax_id       text,
  invoice_number      text,
  invoice_date        date,
  due_date            date,
  currency            char(3),
  subtotal            numeric,
  tax_amount          numeric,
  total               numeric,
  po_reference        text,
  bank_iban           text,
  bank_account        text,
  bank_swift          text,
  field_meta          jsonb not null default '{}',
  checks              jsonb not null default '[]',
  matched_dataset_id  uuid references datasets (id) on delete set null,
  matched_vendor_id   text,
  matched_po_id       text,
  promoted_invoice_id text,
  confirmed_by        uuid references profiles (id),
  confirmed_at        timestamptz,
  created_at          timestamptz not null default now(),
  updated_at          timestamptz not null default now()
);
create index bills_org_inv_idx on bills (org_id, invoice_number);
create index bills_dataset_idx on bills (matched_dataset_id);

create table bill_lines (
  id          uuid primary key default gen_random_uuid(),
  bill_id     uuid not null references bills (id) on delete cascade,
  org_id      uuid not null references organizations (id),
  line_no     int not null,
  description text,
  quantity    numeric,
  unit_price  numeric,
  amount      numeric,
  tax_rate    numeric
);
create index bill_lines_bill_idx on bill_lines (bill_id, line_no);

create table bill_edits (
  id        uuid primary key default gen_random_uuid(),
  bill_id   uuid not null references bills (id) on delete cascade,
  org_id    uuid not null references organizations (id),
  field     text not null,
  old_value jsonb,
  new_value jsonb,
  edited_by uuid references profiles (id),
  edited_at timestamptz not null default now()
);
create index bill_edits_bill_idx on bill_edits (bill_id, edited_at desc);


-- Row Level Security -------------------------------------------------------
-- The backend connects as the database owner and scopes every query itself.
-- Browser-readable policies exist only for what the UI reads directly or
-- needs for Realtime. Raw financial tables have none. Policy embeddings live in Chroma, not here.

alter table organizations    enable row level security;
alter table profiles         enable row level security;
alter table datasets         enable row level security;
alter table employees        enable row level security;
alter table vendors          enable row level security;
alter table purchase_orders  enable row level security;
alter table invoices         enable row level security;
alter table payments         enable row level security;
alter table journal_entries  enable row level security;
alter table audit_logs       enable row level security;
alter table audit_runs       enable row level security;
alter table findings         enable row level security;
alter table risk_models      enable row level security;
alter table suppressions     enable row level security;
alter table finding_challenges enable row level security;
alter table agent_steps      enable row level security;
alter table bill_documents   enable row level security;
alter table bill_extractions enable row level security;
alter table bills            enable row level security;
alter table bill_lines       enable row level security;
alter table bill_edits       enable row level security;
alter table notifications    enable row level security;

create policy org_read on organizations for select using (id = current_org());
create policy org_read on profiles      for select using (org_id = current_org());
create policy org_read on datasets      for select using (org_id = current_org());
create policy org_read on audit_runs    for select using (org_id = current_org());
create policy org_read on findings      for select using (org_id = current_org());
create policy org_read on agent_steps   for select using (org_id = current_org());
create policy org_read on suppressions  for select using (org_id = current_org());
create policy org_read on finding_challenges for select using (org_id = current_org());
create policy own_read on notifications for select using (user_id = auth.uid());

-- Realtime ---------------------------------------------------------------

alter publication supabase_realtime add table agent_steps, audit_runs, notifications;
