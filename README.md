# Vouch AI

**Agents find it. Evidence proves it. You decide.**

Vouch AI is a multi-agent financial audit system. It takes a company's procure-to-pay data
(purchase orders, invoices, payments, journal entries), runs an audit as a LangGraph
workflow, and attaches evidence to every finding. High-risk findings pause the audit until
a human reviewer confirms or rejects them, and only then is the report written.

Control failures hide in the gaps between tables: a payment made twice, an invoice larger
than its purchase order, a person approving their own payment. Vouch AI looks there.

- **Rules find, agents reason.** Detection is deterministic code that returns evidence.
  LLMs plan the audit and write the summary. They never create a finding.
- **Works without an LLM.** Every model call has a deterministic fallback, so demos and
  tests need no API key.
- **Human review never blocks a process.** The graph checkpoints to Postgres and stops. A
  reviewer can respond minutes or days later and the audit resumes from the saved state.
- **Measurable.** A seeded data generator plants known anomalies and keeps a private answer
  key, so precision and recall are computed per rule.

Design details are in [ARCHITECTURE.md](ARCHITECTURE.md). The synthetic dataset is described
in [DATASET.md](DATASET.md).

## How it works

```
planner -> detector -> request_review -> review_gate (pause) -> reporter
                \_____ no high-risk findings _____________________/
```

| Layer | Technology |
|---|---|
| Frontend | Next.js 15, React 19, Tailwind 4, supabase-js |
| Backend | FastAPI, psycopg 3 |
| Agents | LangGraph with a Postgres checkpointer, optional LangChain chat model |
| Rules | pandas |
| Data and auth | Supabase Postgres, Auth (JWT), Realtime |

### Audit checks

| Rule | Logic | Severity |
|---|---|---|
| `duplicate_payment` | Same vendor and amount within 7 days | high |
| `segregation_of_duties` | Creator and approver are the same person | high |
| `approval_limit_breach` | Amount above the approver's limit | high |
| `ghost_vendor` | Payment to a vendor with no purchase orders | high |
| `invoice_po_mismatch` | Invoice more than 5% away from its PO | medium |
| `unrecorded_payment` | Payment with no journal entry | medium |
| `off_hours_posting` | Journal posted at a weekend or 22:00 to 04:59 | low |

High-severity findings require review. To add a rule, see
[the ai-engineer skill](.claude/skills/ai-engineer/SKILL.md).

### Roles

| Role | Can do |
|---|---|
| `admin` | Everything, plus manage users and roles |
| `auditor` | Upload datasets, start audits, view runs and findings |
| `reviewer` | View runs, confirm or reject findings, resume runs |

The first account to sign up becomes `admin`. Later accounts are `auditor`.

## Quick start

Prerequisites: [uv](https://docs.astral.sh/uv/), Node.js 20+, and a Supabase project.

**1. Supabase.** Create a project, then run [supabase/schema.sql](supabase/schema.sql) in the
SQL editor. In Authentication, Providers, Email, turn off email confirmation for local demos.

**2. Backend.**

```
cd backend
cp .env.example .env        # fill in the values below
uv sync
uv run uvicorn app.main:app --reload
```

API docs: http://localhost:8000/docs

| Variable | Required | Notes |
|---|---|---|
| `DATABASE_URL` | yes | Direct connection or session pooler, port **5432**. The transaction pooler (6543) breaks the checkpointer. |
| `SUPABASE_URL` | yes | Used to find the JWKS endpoint |
| `SUPABASE_JWT_SECRET` | no | Only for legacy HS256 projects |
| `LLM_MODEL` | no | LangChain `init_chat_model` string, for example `anthropic:<model>`. Install the matching provider package with `uv add`. |
| `CORS_ORIGINS` | no | Defaults to `["http://localhost:3000"]` |

**3. Frontend.**

```
cd frontend
cp .env.local.example .env.local   # fill in the values below
npm install
npm run dev
```

Open http://localhost:3000. The landing page needs no configuration. Sign-in and the app
pages need these values:

| Variable | Value |
|---|---|
| `NEXT_PUBLIC_SUPABASE_URL` | Project URL |
| `NEXT_PUBLIC_SUPABASE_ANON_KEY` | Publishable (anon) key |
| `NEXT_PUBLIC_API_URL` | `http://localhost:8000` |

Do not run `npm run build` while `npm run dev` is running. They share `.next` and the dev
server will crash. If it does, stop it, delete `frontend/.next`, and start again.

**4. Sample data.**

```
cd backend
uv run python ../data_gen/generate.py --out ../data_gen/out
```

This writes one CSV per table plus `labels.csv`, the private answer key. The API ignores
`labels.csv` if it is uploaded. Add `--hard` to also plant legitimate look-alikes (near-misses)
and write `negatives.csv`.

To describe the data you want in plain English, use the data-creation agent:

```
uv run python ../data_gen/create_dataset.py "realistic data, 800 purchase orders" --out ../data_gen/out
```

## Demo script

1. Open the landing page, click **Get started**, and sign up. You are the admin.
2. On **Audits**, upload the six CSVs from `data_gen/out` (and `audit_logs.csv` if you like).
3. Pick the dataset, optionally type a scope such as "approval controls", and click **Run audit**.
4. Open the run. Agent steps appear live. The run stops at `awaiting review`.
5. Open **Review queue** and confirm or reject each high-risk finding with a note.
6. Reviewing the last finding resumes the run. Open it again to read the report.
7. Show **Admin** to change a user's role, and sign in as a reviewer to see the limited navigation.

## Tests and evaluation

```
cd backend
uv run pytest                              # workflow test, no database needed
uv run python ../data_gen/evaluate.py      # precision and recall per rule
cd ../frontend
npx tsc --noEmit                           # type-check
```

The workflow test uses an in-memory checkpointer and a fake store. It checks that the run
pauses at the review gate, that the finding count matches the labels, that resuming completes
the run, that rejected findings are counted as false positives, and that "Paused" is logged once.

On the default clean data the rules score 1.00 precision and recall. That is a correctness
check, not an accuracy result. Use `evaluate.py --hard` for a meaningful one: it plants
look-alikes and reports how each rule handles them.

## Status

Built and checked: rules, the LangGraph workflow, the generator and evaluator, the workflow
test, the type-check, and the landing page build.

**Not yet verified against a real Supabase project:** dataset upload (`COPY`), the atomic
resume claim, the Postgres checkpointer, JWT verification, role checks, and the frontend pages
in a browser. Run through the demo script above before relying on them.

## Project layout

```
supabase/schema.sql      tables, roles, sign-up trigger, RLS, realtime
data_gen/                generate.py (data + labels.csv), evaluate.py (precision / recall)
backend/app/
  core/                  config, connection pool, JWT verification and role checks
  rules/financial.py     rule catalogue and run_rules()
  agents/                graph, state, explanations, optional LLM loader
  services/              Store (all agent DB access), run start / resume, upload tables
  api/routes/            datasets, runs, findings, admin
backend/tests/           workflow test
frontend/app/            landing, login, audits, runs/[id], review, admin
frontend/components/     Shell (auth gate and nav), badges
frontend/lib/            Supabase client, typed API client
.claude/                 project skills and agents for frontend, backend and AI work
```

## Known limitations

- Background tasks run inside the API process. A crash mid-run leaves the run in its last status.
- Each run loads the whole dataset into pandas, which suits up to hundreds of thousands of rows.
- All sign-ups join one demo organisation. Multi-organisation onboarding is not built.
- Rejected findings do not yet feed back into rule thresholds.
- The generator plants the seven architecture anomalies and hard negatives for them. The five
  extra rules in [DATASET.md](DATASET.md) have no rule code yet, so they are not generated.

## Roadmap

1. Harder synthetic data with near-misses, so precision and recall mean something.
2. Compliance agent with RAG over policy documents, citing the clause each finding breaks.
3. Statistical detection (Benford's law, Isolation Forest) with confidence below 1.0.
4. Evaluation chapter: per-rule precision and recall, reviewer agreement, latency, LLM versus no-LLM planner.
5. PDF report export with evidence.
6. Worker queue with retries and stuck-run recovery.

## Working on this repo with Claude Code

[CLAUDE.md](CLAUDE.md) holds the project rules. Three specialist agents and matching skills
live in `.claude/`: `frontend-developer`, `backend-developer` and `ai-engineer`.
