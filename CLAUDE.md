# Vouch AI

Multi-agent financial audit system. Deterministic rules find anomalies, a LangGraph
workflow plans and reports, and a human reviewer confirms high-risk findings.
Read `ARCHITECTURE.md` before changing structure and `DATASET.md` before touching data.

## Layout

```
supabase/schema.sql      tables, roles, sign-up trigger, RLS, realtime
data_gen/                generate.py (seeded data, labels.csv, negatives.csv), evaluate.py (precision/recall),
                         create_dataset.py (data-creation agent)
backend/app/             FastAPI: core/, rules/, agents/, services/, api/routes/
backend/tests/           workflow test (in-memory checkpointer + fake store)
frontend/                Next.js 15, React 19, Tailwind 4: landing, login, audits, runs, review, admin
```

## Commands

```
cd backend && uv sync
cd backend && uv run uvicorn app.main:app --reload
cd backend && uv run pytest
cd backend && uv run python ../data_gen/evaluate.py
cd frontend && npm run dev
cd frontend && npx tsc --noEmit
```

## Rules for this repo

- **Python tooling is `uv`.** Use `uv add`, `uv run`, `uv sync`. Never `pip install` or bare `python`.
- **Rules find, agents reason.** Findings come only from deterministic code in
  `backend/app/rules/financial.py`. An LLM may plan and summarise, never create a finding.
- **Every LLM call needs a deterministic fallback.** Tests and demos run with no API key.
- **The database is the source of truth.** No important state in process memory.
  Findings live in the `findings` table, not in `AuditState`.
- **Scope every query by `org_id`.** The backend connects as the DB owner, so RLS does not
  protect it. New browser-readable tables need an explicit RLS policy; raw financial tables get none.
- **Do not run `npm run build` in `frontend/` while `npm run dev` is running.** They share
  `.next` and the dev server crashes with `__webpack_modules__[moduleId] is not a function`.
  If it happens, stop dev, delete `.next`, restart.
- **Database URL must be the direct connection or session pooler (port 5432).** The
  transaction pooler (6543) breaks the LangGraph checkpointer.
- **Bash heredocs with many quotes break.** Write multi-line files with the Write tool.

## Verify before saying done

- Backend change: `uv run pytest` and `uv run python ../data_gen/evaluate.py`.
- Frontend change: `npx tsc --noEmit`. For visual work, say plainly that you have not seen it in a browser.
- The Postgres paths (upload `COPY`, atomic resume claim, checkpointer) and JWT verification
  are not covered by tests. Do not claim they work unless you ran them against real Supabase.

## Specialist agents and skills

| Role | Agent | Skill |
|---|---|---|
| Next.js UI, landing page, theme | `frontend-developer` | `frontend-dev` |
| FastAPI, Postgres, auth, API | `backend-developer` | `backend-dev` |
| Rules, LangGraph, LLM, evaluation | `ai-engineer` | `ai-engineer` |
