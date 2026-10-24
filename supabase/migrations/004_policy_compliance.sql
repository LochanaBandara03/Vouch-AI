-- Compliance agent: the policy clauses each finding cites. Policy embeddings live in a local Chroma
-- index, not in Postgres. Run once in the Supabase SQL editor after 003. Safe to re-run.

alter table findings add column if not exists policy_refs jsonb not null default '[]';
