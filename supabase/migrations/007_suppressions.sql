-- Reviewer suppressions. Run once in the Supabase SQL editor after 006. Safe to re-run. Apply this before
-- deploying the matching backend: the detector reads suppressions and writes the new finding status.
--
-- A suppression is a rule id plus a match key (jsonb) taken from a rejected finding's evidence. The detector
-- saves later findings with an equal key as status 'suppressed'. Nothing is deleted.

create table if not exists suppressions (
  id         uuid primary key default gen_random_uuid(),
  org_id     uuid not null references organizations (id),
  rule_id    text not null,
  match      jsonb not null,
  reason     text,
  created_by uuid references profiles (id),
  created_at timestamptz default now()
);
create index if not exists suppressions_org_rule_idx on suppressions (org_id, rule_id);

alter table suppressions enable row level security;
drop policy if exists org_read on suppressions;
create policy org_read on suppressions for select using (org_id = current_org());

-- The status check constraint is the one Postgres named for the inline check on findings.status.
alter table findings drop constraint if exists findings_status_check;
alter table findings add constraint findings_status_check
  check (status in ('open', 'pending_review', 'approved', 'rejected', 'suppressed'));

-- Which suppression hid a finding, for the per-suppression count. Plain uuid, no foreign key, so deleting a
-- suppression leaves old findings as they were.
alter table findings add column if not exists suppression_id uuid;
create index if not exists findings_suppression_idx on findings (suppression_id) where suppression_id is not null;
