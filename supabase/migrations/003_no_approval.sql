-- Sign-ups choose Auditor or Reviewer and are active immediately. No admin approval.
-- Run once in the Supabase SQL editor after 002. Safe to re-run.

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

  -- The first account is admin. Everyone else gets the role they picked, active at once.
  insert into profiles (id, org_id, email, role, status)
  values (new.id, org, new.email, case when first_user then 'admin' else chosen end, 'active');
  return new;
end $$;

drop trigger if exists on_auth_user_created on auth.users;
create trigger on_auth_user_created
  after insert on auth.users
  for each row execute function handle_new_user();
