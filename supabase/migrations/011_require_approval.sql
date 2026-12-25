-- New sign-ups wait for admin approval again (undoes 003), and only approved accounts can read
-- through the database. Run once in the Supabase SQL editor. Safe to re-run.
-- Accounts that already exist stay active: check the user list after running this.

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

-- Every org_read policy goes through this function, so a pending account reads no organisation data.
create or replace function current_org() returns uuid
language sql stable security definer set search_path = public as $$
  select org_id from profiles where id = auth.uid() and status = 'active'
$$;
