-- 010: In-app notifications between auditors and reviewers.
-- Keep in step with supabase/schema.sql. Run once in the Supabase SQL editor.

create table if not exists notifications (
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
create index if not exists notifications_user_idx on notifications (user_id, created_at desc);
create index if not exists notifications_run_idx on notifications (run_id, kind, created_at desc);
create index if not exists notifications_unread_idx on notifications (user_id) where read_at is null;

-- Each user reads only their own notifications in the browser (Realtime needs this). Only the backend writes.
alter table notifications enable row level security;
drop policy if exists own_read on notifications;
create policy own_read on notifications for select using (user_id = auth.uid());

do $$
begin
  if not exists (select 1 from pg_publication_tables
                 where pubname = 'supabase_realtime' and schemaname = 'public' and tablename = 'notifications') then
    alter publication supabase_realtime add table notifications;
  end if;
end $$;
