-- Risk score, reasons, triage features and review mode on findings. Run once in the Supabase SQL
-- editor after 005. Safe to re-run. The backend writes these columns, so apply this before
-- deploying the matching backend. review_mode stays null for findings reviewed before this
-- migration (single and bulk cannot be told apart), and the reviewer prior ignores null.

alter table findings add column if not exists risk_score      real  not null default 0;
alter table findings add column if not exists risk_reasons    jsonb not null default '[]';
alter table findings add column if not exists triage_features jsonb not null default '{}';
alter table findings add column if not exists review_mode     text
  check (review_mode in ('single', 'bulk'));

create index if not exists findings_queue_idx on findings (org_id, risk_score desc)
  where status = 'pending_review';

-- Trained triage models. A model is saved inactive and only an admin activates it (one active per org).
-- Read through the API only, so RLS is on with no browser policy.
create table if not exists risk_models (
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
create unique index if not exists risk_models_one_active_idx on risk_models (org_id) where is_active;
alter table risk_models enable row level security;

-- The active model's score for a pending finding. Used to order the queue only; null when no model is active.
alter table findings add column if not exists p_confirm     real;
alter table findings add column if not exists risk_model_id uuid references risk_models (id);

create index if not exists findings_model_queue_idx on findings (org_id, p_confirm desc nulls last)
  where status = 'pending_review';
