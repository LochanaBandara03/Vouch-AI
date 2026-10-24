-- Role requests with admin approval. Run once in the Supabase SQL editor on an existing project.
-- Safe to run again. Existing profiles stay active.

alter table profiles
  add column if not exists status text not null default 'active';

alter table profiles
  add column if not exists requested_role app_role;

do $$
begin
  if not exists (select 1 from pg_constraint where conname = 'profiles_status_check') then
    alter table profiles
      add constraint profiles_status_check check (status in ('pending', 'active'));
  end if;
end $$;

-- First user: admin, active. Everyone else: the requested role (auditor or reviewer,
-- default auditor), pending until an admin approves. 'admin' from metadata is ignored.
create or replace function handle_new_user() returns trigger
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

drop trigger if exists on_auth_user_created on auth.users;
create trigger on_auth_user_created
  after insert on auth.users
  for each row execute function handle_new_user();
