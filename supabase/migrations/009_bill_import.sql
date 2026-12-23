-- 009: Bulk invoice/bill PDF import, OCR extraction, human review, and dataset promotion.
-- Keep in step with supabase/schema.sql.

create table if not exists bill_documents (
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
create index if not exists bill_documents_org_status_idx on bill_documents (org_id, status);

create table if not exists bill_extractions (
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
create index if not exists bill_extractions_doc_idx on bill_extractions (document_id, created_at desc);

create table if not exists bills (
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
create index if not exists bills_org_inv_idx on bills (org_id, invoice_number);
create index if not exists bills_dataset_idx on bills (matched_dataset_id);

create table if not exists bill_lines (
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
create index if not exists bill_lines_bill_idx on bill_lines (bill_id, line_no);

create table if not exists bill_edits (
  id        uuid primary key default gen_random_uuid(),
  bill_id   uuid not null references bills (id) on delete cascade,
  org_id    uuid not null references organizations (id),
  field     text not null,
  old_value jsonb,
  new_value jsonb,
  edited_by uuid references profiles (id),
  edited_at timestamptz not null default now()
);
create index if not exists bill_edits_bill_idx on bill_edits (bill_id, edited_at desc);

alter table bill_documents   enable row level security;
alter table bill_extractions enable row level security;
alter table bills            enable row level security;
alter table bill_lines       enable row level security;
alter table bill_edits       enable row level security;
