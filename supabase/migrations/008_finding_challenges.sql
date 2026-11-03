-- Evidence-and-challenge stage: one ADVISORY row per high-risk finding, written by the investigator,
-- skeptic and adjudicator agents (backend/app/agents/challenge.py). Run once in the Supabase SQL editor
-- after 007. Safe to re-run. Apply this before deploying the matching backend: without the table the
-- challenge step logs 'failed' and the run still pauses for review as before.
--
-- The agents never write to findings. The recommendation is advice for the reviewer and has no effect on
-- the finding's status, the review queue or the report.

create table if not exists finding_challenges (
  id             uuid primary key default gen_random_uuid(),
  finding_id     uuid not null unique references findings (id) on delete cascade,
  run_id         uuid not null references audit_runs (id) on delete cascade,
  org_id         uuid not null references organizations (id),
  rule_id        text not null,
  recommendation text not null check (recommendation in ('likely_true', 'likely_false_positive', 'unsure')),
  reasoning      text not null,
  evidence       jsonb not null default '{}',   -- the investigator's evidence pack: lookups, facts, cited records
  arguments      jsonb not null default '[]',   -- the skeptic's legitimate explanations
  mode           text not null check (mode in ('llm', 'rules')),
  model          text,
  guard          text,                          -- why a model verdict was not used, if it was not
  trace          jsonb not null default '{}',
  created_at     timestamptz not null default now()
);
create index if not exists finding_challenges_run_idx on finding_challenges (run_id);
create index if not exists finding_challenges_org_idx on finding_challenges (org_id);

-- Browser-readable by organisation, like findings. Only the backend writes.
alter table finding_challenges enable row level security;
drop policy if exists org_read on finding_challenges;
create policy org_read on finding_challenges for select using (org_id = current_org());
