# Vouch AI

**Agents find it. Evidence proves it. You decide.**

Vouch AI is a multi-agent financial audit system. It takes a company's procure-to-pay data
(purchase orders, invoices, payments, journal entries), runs an audit as a LangGraph
workflow, and attaches evidence to every finding. Each finding also cites the company policy
clause it breaks. High-risk findings pause the audit until a human reviewer confirms or rejects
them, and only then is the report written.

Control failures hide in the gaps between tables: a payment made twice, an invoice larger
than its purchase order, a person approving their own payment. Vouch AI looks there.

- **Rules find, agents reason.** Detection is deterministic code that returns evidence.
  LLMs plan the audit and write the summary. The compliance agent chooses which policy clause
  a finding cites. None of them create a finding.
- **Works without an LLM.** Every model call has a deterministic fallback, so demos and
  tests need no API key. The policy embeddings run locally and need no key either.
- **Human review never blocks a process.** The graph checkpoints to Postgres and stops. A
  reviewer can respond minutes or days later and the audit resumes from the saved state.
- **Measurable.** A seeded data generator plants known anomalies and keeps a private answer
  key, so precision and recall are computed per rule.

Design details are in [ARCHITECTURE.md](ARCHITECTURE.md). The synthetic dataset is described
in [DATASET.md](DATASET.md). The policy the compliance agent cites is in
[policies/company_policies.md](policies/company_policies.md).

## How it works

```
planner -> detector -> compliance -> request_review -> review_gate (pause) -> reporter
                \______ no high-risk findings ______________________________________/
```

- **Planner** chooses which checks to run for the auditor's scope.
- **Detector** runs the chosen rules and saves each finding with its evidence.
- **Compliance** finds the policy clauses each finding breaks. Clauses for the finding's rule are
  ranked by similarity in a local vector index, and the top two are saved on the finding.
- **Review gate** pauses the audit while high-risk findings wait for a person.
- **Reporter** writes the summary once the findings are settled.

| Layer | Technology |
|---|---|
| Frontend | Next.js 15, React 19, Tailwind 4, supabase-js |
| Backend | FastAPI, psycopg 3 |
| Agents | LangGraph with a Postgres checkpointer, optional LangChain chat model |
| Policy search | FastEmbed (`BAAI/bge-small-en-v1.5`, local, 384 dimensions) and a Chroma index on disk |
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

### Policy citations

`policies/company_policies.md` is a procure-to-pay control policy with 40 clauses across nine
sections. Each clause that a rule tests lists that rule on a `Rules:` line. Clauses that test
nothing, such as roles and records retention, are kept for reference and not cited.

Policy embeddings are stored in a Chroma index at `backend/data/chroma`, scoped by organisation.
When a finding is cited, its rule's clauses are ranked by similarity to the finding's
explanation, and the top two are saved. If the index is empty, the rule's first two clauses are
cited instead and a warning is logged.

To change the policy, edit the markdown file and run the ingest command again.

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
If the project was created before the compliance agent, also run the files in
[supabase/migrations/](supabase/migrations/) that it lacks, in order. `004_policy_compliance.sql`
adds the `policy_refs` column that stores citations.

**2. Backend.**

```
cd backend
cp .env.example .env        # fill in the values below
uv sync
uv run python -m app.agents.compliance    # build the policy index, once per machine
uv run uvicorn app.main:app --reload
```

API docs: http://localhost:8000/docs

| Variable | Required | Notes |
|---|---|---|
| `DATABASE_URL` | yes | Direct connection or session pooler, port **5432**. The transaction pooler (6543) breaks the checkpointer. |
| `SUPABASE_URL` | yes | Used to find the JWKS endpoint |
| `SUPABASE_JWT_SECRET` | no | Only for legacy HS256 projects |
| `LLM_MODEL` | no | LangChain `init_chat_model` string, for example `groq:openai/gpt-oss-120b`. Install the matching provider package with `uv add`. |
| `GROQ_API_KEY` | with a `groq:` model | Without it the planner and reporter use their fallbacks |
| `CHROMA_PATH` | no | Where the policy index is stored. Defaults to `data/chroma` inside `backend/`. |
| `CORS_ORIGINS` | no | Defaults to `["http://localhost:3000"]` |

The ingest command needs `DATABASE_URL` only to look up the organisation ID. The first run
downloads the embedding model, about 130 MB.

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
4. Open the run. Agent steps appear live, including the Compliance card. The run stops at
   `awaiting review`.
5. Open **Review queue** and confirm or reject each high-risk finding with a note. Each finding
   shows the policy clauses it cites.
6. Reviewing the last finding resumes the run. Open it again to read the report.
7. Show **Admin** to change a user's role, and sign in as a reviewer to see the limited navigation.

## Tests and evaluation

```
cd backend
uv run pytest                              # workflow, agents and compliance tests, no database needed
uv run python ../data_gen/evaluate.py      # precision and recall per rule
cd ../frontend
npx tsc --noEmit                           # type-check
```

The workflow test uses an in-memory checkpointer and a fake store. It checks that the run
pauses at the review gate, that the finding count matches the labels, that every finding is cited
before the pause, that resuming completes the run, that rejected findings are counted as false
positives, and that "Paused" is logged once. The compliance tests check the policy parser, the
fallback, the ranking and the org and rule filters against a real Chroma index in a temporary folder.

On the default clean data the rules score 1.00 precision and recall. That is a correctness
check, not an accuracy result. Use `evaluate.py --hard` for a meaningful one: it plants
look-alikes and reports how each rule handles them.

## Status

Built and checked: rules, the LangGraph workflow, the compliance agent and its policy index, the
generator and evaluator, the test suite, the type-check, and the landing page build.

**Not yet verified against a real Supabase project:** dataset upload (`COPY`), the atomic
resume claim, the Postgres checkpointer, saving `policy_refs`, JWT verification, role checks,
and the frontend pages in a browser. The policy index has been checked locally, and the
migration and the ingest have run against the database. A full audit that cites clauses has not
yet been run end to end. Run through the demo script above before relying on them.

## Project layout

```
supabase/schema.sql        tables, roles, sign-up trigger, RLS, realtime
supabase/migrations/       upgrades for existing projects, run in order
policies/company_policies.md   procure-to-pay policy the compliance agent cites
data_gen/                  generate.py (data + labels.csv), evaluate.py (precision / recall)
backend/app/
  core/                    config, connection pool, JWT verification and role checks
  rules/financial.py       rule catalogue and run_rules()
  agents/                  graph, planner, compliance (policy citations), reporter, explanations, LLM loader
  services/                Store (Postgres access), policy_index (Chroma), run start / resume, upload tables
  api/routes/              datasets, runs, findings, dashboard, admin
backend/data/chroma/       policy index (generated, git-ignored)
backend/tests/             workflow, agents, compliance, data creator and role request tests
frontend/app/              landing, login, audits, runs/[id], review, admin
frontend/components/       Shell (auth gate and nav), badges, agent pipeline, reports, policy chips
frontend/lib/              Supabase client, typed API client
.claude/                   project skills and agents for frontend, backend and AI work
```

## Known limitations

- Background tasks run inside the API process. A crash mid-run leaves the run in its last status.
- Each run loads the whole dataset into pandas, which suits up to hundreds of thousands of rows.
- All sign-ups join one demo organisation. Multi-organisation onboarding is not built.
- Rejected findings do not yet feed back into rule thresholds.
- The policy index lives on the machine that ran the ingest. Each machine needs its own ingest.
- The report text does not yet mention the cited clauses.
- The generator plants the seven architecture anomalies and hard negatives for them. The five
  extra rules in [DATASET.md](DATASET.md) have no rule code yet, so they are not generated.

## Roadmap

1. Harder synthetic data with near-misses, so precision and recall mean something.
2. Reporter cites the policy clauses in the executive summary.
3. Compliance evaluation: check whether the cited clause matches a labelled one.
4. Statistical detection (Benford's law, Isolation Forest) with confidence below 1.0.
5. Evaluation chapter: per-rule precision and recall, reviewer agreement, latency, LLM versus no-LLM planner.
6. PDF report export with evidence.
7. Worker queue with retries and stuck-run recovery.

## Working on this repo with Claude Code

[CLAUDE.md](CLAUDE.md) holds the project rules. Three specialist agents and matching skills
live in `.claude/`: `frontend-developer`, `backend-developer` and `ai-engineer`.
