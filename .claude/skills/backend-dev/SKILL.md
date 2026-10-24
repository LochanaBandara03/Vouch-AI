---
name: backend-dev
description: Conventions for the Vouch AI FastAPI backend and Supabase Postgres schema. Use when adding endpoints, changing auth or roles, editing schema.sql, or touching the connection pool, uploads, or run services.
---

# Backend conventions

Stack: FastAPI, psycopg 3 with `psycopg_pool`, Supabase Auth JWTs, uv.

## Request flow

JWT (`core/security.py`) -> `get_current_user` looks up `role` and `org_id` in `profiles`
-> `require_role(...)` -> route -> raw SQL through `pool.connection()`.

The role comes from `profiles`, not the token, so role changes apply on the next request.

## Adding an endpoint

1. Add a route in `app/api/routes/<area>.py`. Routers are registered in `app/main.py`.
2. Protect it: `Depends(get_current_user)` for any role, `Depends(require_role("admin", ...))` otherwise.
3. **Every query includes `org_id = user.org_id`.** The backend connects as the DB owner,
   so RLS does not protect these queries.
4. Use parameterised SQL (`%s`). Never format user input into SQL. Table names in f-strings
   must come from `services/tables.py`, never from the request.
5. 404 for missing or other-org rows, 403 for role, 409 for state conflicts.
6. Add the endpoint to the table in `ARCHITECTURE.md` section 9 and to `frontend/lib/api.ts`.

## Database

- Connection settings are shared by the API and `PostgresSaver`: `autocommit=True`,
  `row_factory=dict_row`, `prepare_threshold=0`. Do not change them per call site.
- `DATABASE_URL` must be the direct connection or session pooler (5432). Not 6543.
- Schema changes go in `supabase/schema.sql`. New browser-readable tables need an RLS
  policy and, for live updates, an entry in the realtime publication. Raw financial tables
  and `policy_chunks` get no policy on purpose.
- Domain tables are keyed `(dataset_id, natural_id)` and carry `org_id`.
- Timestamps are `timestamp` without time zone on purpose. The off-hours rule needs local hours.

## Runs and review

- Background work uses FastAPI `BackgroundTasks` calling `services/runs.run_graph`.
- Resume goes through `claim_resume`, one atomic `update ... where status = 'awaiting_review'
  and not exists (pending findings)`. Only the caller that gets a row back resumes the graph.
  Never replace it with a read-then-write.
- Uploads parse CSVs, then `COPY` all tables inside one transaction. A bad file leaves nothing behind.

## Verify

- `uv run pytest` (workflow only).
- App imports: `DATABASE_URL=postgresql://x SUPABASE_URL=https://x.supabase.co uv run python -c "from app.main import app; print(sorted(app.openapi()['paths']))"`
- Untested without a real Supabase: upload `COPY`, the resume claim, the checkpointer, JWT
  verification. Do not report these as working unless you ran them.

## Tooling

Use `uv add <pkg>` and `uv run`. Never `pip install` or bare `python`.
