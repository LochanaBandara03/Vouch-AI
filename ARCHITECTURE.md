# Architecture

This document describes how the multi-agent financial audit system is built and
why. It covers the layers, the agent workflow, the human-in-the-loop design,
authentication, the data model, the API, and the decisions behind them. Setup
steps and the demo script are in `README.md`.

## 1. Purpose and scope

Companies record procure-to-pay activity across several tables: purchase
orders, invoices, payments, and journal entries. Control failures hide in the
gaps between those tables. Examples include a payment made twice, an invoice
larger than its purchase order, or a person approving their own payment.

The system takes a company's procure-to-pay data and runs an audit using a
LangGraph agent workflow. Each finding comes with its evidence. High-risk
findings must be confirmed or rejected by a human reviewer before the audit
report is written.

Real company audit data is not available, so the project uses a seeded
synthetic data generator. It injects known anomalies and keeps a private answer
key, which makes detection quality measurable.

## 2. Design principles

| Principle | What it means in practice |
|---|---|
| Rules find, agents reason | Detection is deterministic code with evidence. LLMs plan the audit and write summaries. They never create findings. |
| The database is the single source of truth | Runs, findings, agent steps, and paused graph state all live in Postgres. No important state is held in process memory. |
| Human review never blocks a process | The graph checkpoints and stops. A reviewer can respond minutes or days later, and the graph resumes from the saved state. |
| Works without an LLM | Every LLM call has a deterministic fallback, so demos and tests do not depend on an API key or network access. |
| Least privilege | Three roles, every query scoped to the user's organisation, and RLS on everything the browser can read directly. |

## 3. System overview

```mermaid
flowchart TB
    subgraph FE["Frontend · Next.js"]
        L[Login] --- D[Audits dashboard] --- RD[Run detail] --- RQ[Review queue] --- AD[Admin]
    end
    subgraph BE["Backend · FastAPI"]
        G[JWT guard + role checks] --> API[REST API] --> JR[Background job runner]
    end
    subgraph AG["Agent layer · LangGraph"]
        P[planner] --> DT[detector] --> RR[request_review] --> RG[review_gate ⏸] --> RP[reporter]
        DT -. no high-risk findings .-> RP
    end
    subgraph SB["Supabase"]
        AU[Auth · issues JWTs]
        PG[(Postgres · data, runs, findings, agent_steps, checkpoints)]
        RT[Realtime]
        VEC[(pgvector · policy docs, final phase)]
    end

    FE -- "Bearer JWT" --> BE
    FE -- "sign in" --> AU
    RT -- "live run progress" --> FE
    JR --> AG
    AG --> PG
    BE --> PG
    PG --> RT
```

| Layer | Technology | Responsibility |
|---|---|---|
| Frontend | Next.js 15, React 19, Tailwind 4, supabase-js | Sign-in, dataset upload, starting audits, live run progress, review queue, user admin |
| Backend | FastAPI, psycopg 3 | JWT verification, role checks, organisation scoping, uploads, starting and resuming runs |
| Agent layer | LangGraph 1.x, optional LangChain chat model | Audit workflow, human-in-the-loop pause and resume |
| Rules | pandas | Deterministic audit checks that return evidence |
| Data | Supabase Postgres, Auth, Realtime, pgvector | Persistence, identity, live updates, embeddings (final phase) |

## 4. Repository layout

```
supabase/schema.sql          tables, roles, sign-up trigger, RLS, realtime publication
data_gen/generate.py         synthetic data, injected anomalies, hard negatives, labels.csv answer key
data_gen/create_dataset.py   data-creation agent (LangGraph: interpret, generate, verify)
data_gen/evaluate.py         precision / recall of the rules against labels.csv
backend/app/
  main.py                    app startup: DB pool, checkpointer, graph
  core/config.py             settings from environment
  core/db.py                 shared psycopg connection pool
  core/security.py           JWT verification, CurrentUser, require_role()
  rules/financial.py         rule catalogue (RULES) and run_rules()
  agents/state.py            AuditState, the graph's shared state
  agents/graph.py            build_graph(): nodes, edges, interrupt
  agents/planner.py          planner agent: plan_audit(), structured output, fallback to every rule
  agents/reporter.py         reporter agent: write_report(), rejects numbers not in the facts
  agents/explain.py          plain-English explanation per finding
  agents/llm.py              optional chat model loader
  services/store.py          Store protocol and PgStore (all agent DB access)
  services/runs.py           start_run(), resume_run(), mark_failed()
  services/lifecycle.py      run statuses, legal transitions, active and counted sets
  services/tables.py         uploadable tables and their columns
  api/routes/                datasets, runs, findings, dashboard, admin
backend/tests/               workflow test with an in-memory checkpointer
frontend/app/                login, audits, runs/[id], review, admin pages
frontend/components/         Shell (auth gate + nav), status and severity badges
frontend/lib/                supabase client, typed API client
```

## 5. Authentication and authorisation

### 5.1 Flow

```mermaid
sequenceDiagram
    participant U as Browser
    participant SA as Supabase Auth
    participant API as FastAPI
    participant DB as Postgres

    U->>SA: signInWithPassword(email, password)
    SA-->>U: session with access token (JWT)
    U->>API: GET /runs  (Authorization: Bearer JWT)
    API->>API: verify signature, audience = "authenticated"
    API->>DB: select role, org_id from profiles where id = sub
    DB-->>API: role, org_id
    API-->>U: runs for that organisation only
```

Supabase Auth issues the JWT, which satisfies the JWT authentication
requirement in the project proposal without building a custom login system.
`core/security.py` verifies it in one of two ways:

- **Asymmetric keys (default for new projects).** The public key comes from
  `{SUPABASE_URL}/auth/v1/.well-known/jwks.json`, and ES256 and RS256 are
  accepted.
- **Legacy HS256 secret.** This is used when `SUPABASE_JWT_SECRET` is set.

The role is read from `profiles`, not from the token. A role change therefore
takes effect on the user's next request.

### 5.2 Roles

| Role | Can do |
|---|---|
| `admin` | Everything, plus listing users, approving accounts and changing roles |
| `auditor` | Upload datasets, start audits, view runs and findings |
| `reviewer` | View runs and findings, review findings, resume runs |

A database trigger creates a profile for each new sign-up. The first user
becomes `admin` with status `active`. Every later user picks `auditor` or
`reviewer` at sign-up (auth metadata `requested_role`, default `auditor`;
`admin` is never accepted). Their profile starts with `status = 'pending'`,
`role` and `requested_role` set to that choice, and waits for an admin to
approve it. A pending account may only call `GET /me`; every other route
returns `403 "Your account is waiting for admin approval"`. The gate lives in
one place, `get_current_user` in `core/security.py`; `/me` uses `get_any_user`
instead. An admin cannot remove their own admin role.

Migration for existing projects: `supabase/migrations/002_role_requests.sql`.

### 5.3 Organisation scoping and RLS

The backend connects as the database owner and adds `org_id = user.org_id` to
every query. Row Level Security is enabled on all tables. Browser-readable
policies exist only for `organizations`, `profiles`, `datasets`, `audit_runs`,
`findings`, and `agent_steps`, which Realtime needs. The raw financial tables
and `policy_chunks` have no browser policies, so only the backend can read
them.

## 6. Data model

```mermaid
erDiagram
    organizations ||--o{ profiles : has
    organizations ||--o{ datasets : owns
    datasets ||--o{ employees : contains
    datasets ||--o{ vendors : contains
    datasets ||--o{ purchase_orders : contains
    datasets ||--o{ invoices : contains
    datasets ||--o{ payments : contains
    datasets ||--o{ journal_entries : contains
    datasets ||--o{ audit_runs : "audited by"
    audit_runs ||--o{ findings : produces
    audit_runs ||--o{ agent_steps : logs
    profiles ||--o{ findings : reviews
```

**Identity.** `organizations` and `profiles`. Each profile links to
`auth.users` and has a role from the `app_role` enum.

**Datasets.** `datasets` holds the upload's metadata and row counts. The six
domain tables carry `dataset_id` and `org_id`, and their primary key is
`(dataset_id, natural_id)`. The same synthetic file set can therefore be
uploaded many times. Timestamps use `timestamp` without a time zone on purpose,
because they are company-local times and the off-hours check depends on local
hours.

**Audit work.**
- `audit_runs` holds the status, current step, plan, summary, report, and error.
- `findings` holds the rule, severity, record reference, evidence (jsonb),
  explanation, confidence, the `requires_review` flag, the review status, and
  who reviewed it.
- `agent_steps` is an append-only trace of every agent action: the audit trail
  of the auditor itself.

**Final phase.** `policy_chunks` stores embedded policy text as `vector(1536)`.

LangGraph creates its own checkpoint tables in the same database when the
backend starts (`PostgresSaver.setup()`).

## 7. Agent workflow

### 7.1 Graph

```mermaid
stateDiagram-v2
    [*] --> planner
    planner --> detector
    detector --> request_review: review_required > 0
    detector --> reporter: review_required = 0
    request_review --> review_gate
    review_gate --> reporter: resumed with Command(resume)
    reporter --> [*]
```

There is one LangGraph thread per audit run, with `thread_id = run_id`.

### 7.2 Shared state (`AuditState`)

| Field | Set by | Meaning |
|---|---|---|
| `run_id`, `dataset_id`, `org_id`, `scope` | API at start | Inputs |
| `checks`, `plan_reason` | planner | Which rules to run and why |
| `findings_count`, `review_required` | detector | Totals; `review_required` drives the branch |
| `summary` | reporter | Final counts |

Findings themselves are not kept in graph state. They live in the `findings`
table, which keeps checkpoints small and lets the UI read findings directly.

### 7.3 Nodes

| Node | LLM use | Deterministic behaviour | Writes |
|---|---|---|---|
| `planner` | Chooses relevant rules from the catalogue for the auditor's scope, with structured output | No scope, no LLM, or an LLM error means every rule runs | `audit_runs.plan`, a step |
| `detector` | None | Loads the dataset frames, runs the selected rules, adds an explanation to each finding | `findings`, a step |
| `request_review` | None | Marks the run `awaiting_review` and logs the pause | `audit_runs.status`, a step |
| `review_gate` | None | Calls `interrupt()`, so the graph stops here | A step after resuming |
| `reporter` | Writes an executive summary from the counts and top findings only | Template report if there is no LLM or the call fails | `summary`, `report`, `completed` status |

### 7.4 Audit rules

All rules live in `rules/financial.py`. Each one returns findings with
`confidence = 1.0`, and `requires_review` is true for high severity.

| Rule | Logic | Severity |
|---|---|---|
| `duplicate_payment` | Same vendor and amount paid within 7 days | high |
| `segregation_of_duties` | `created_by = approved_by` | high |
| `approval_limit_breach` | Amount above the approver's `approval_limit` | high |
| `ghost_vendor` | Payment to a vendor with no purchase orders | high |
| `invoice_po_mismatch` | Invoice differs from its PO by more than 5% | medium |
| `unrecorded_payment` | Payment with no journal entry | medium |
| `off_hours_posting` | Journal posted at a weekend or 22:00–04:59 | low |

To add a rule, write a function that takes the frames and returns findings,
then register it in `RULES`. The planner, detector, explanations, and report
pick it up automatically. Add an explanation template in `agents/explain.py`.

## 8. Human in the loop

### 8.1 Sequence

```mermaid
sequenceDiagram
    participant A as Auditor
    participant API as FastAPI
    participant G as LangGraph
    participant DB as Postgres
    participant R as Reviewer

    A->>API: POST /runs
    API->>DB: insert audit_runs (queued)
    API-)G: background: invoke(initial state)
    G->>DB: findings (high = pending_review)
    G->>DB: status = awaiting_review
    G->>DB: checkpoint saved at review_gate
    Note over G: process is free, nothing waits in memory
    R->>API: POST /findings/{id}/review (repeated)
    API->>DB: update finding status
    API->>DB: atomic claim: awaiting_review → resuming, only if none pending
    API-)G: background: invoke(Command(resume))
    G->>DB: reporter writes summary + report, status = completed
```

### 8.2 Why the review step is split into two nodes

When a graph resumes, LangGraph re-runs the interrupted node from its first
line, and `interrupt()` then returns the resume value. Any side effect placed
before `interrupt()` in the same node would therefore run twice. That is why
the status change and the "Paused" log entry live in `request_review`, and
`review_gate` contains only the `interrupt()` call and the post-resume log. The
workflow test checks that "Paused" is logged exactly once.

### 8.3 Preventing a double resume

Two reviewers could finish the last two findings at the same moment. The resume
is guarded by a single atomic update:

```sql
update audit_runs set status = 'resuming'
where id = :run and status = 'awaiting_review'
  and not exists (select 1 from findings where run_id = :run and status = 'pending_review')
returning id;
```

Only the request that gets a row back resumes the graph. `POST
/runs/{id}/resume` uses the same guard and returns `409` while findings are
still pending.

### 8.4 Run status lifecycle

```mermaid
stateDiagram-v2
    [*] --> queued
    queued --> planning
    planning --> detecting
    detecting --> awaiting_review
    detecting --> reporting
    awaiting_review --> resuming
    resuming --> reporting
    reporting --> completed
    planning --> failed
    detecting --> failed
    reporting --> failed
```

`services/lifecycle.py` is the source of truth for this diagram. Every status write
checks its move there (and in SQL), so an illegal move raises instead of saving.
The API returns `active` and `findings_counted` flags on each run, and the frontend
reads those rather than keeping its own status lists.

Finding statuses are `open` for findings that need no review, `pending_review`,
`approved`, and `rejected`. Rejected findings are excluded from the report
totals and counted as false positives.

## 9. API reference

All endpoints except `/health` require `Authorization: Bearer <JWT>`.

| Method | Path | Roles | Purpose |
|---|---|---|---|
| GET | `/health` | public | Liveness check |
| GET | `/me` | any, including pending | Current user: `id, email, role, status, requested_role, org_id`. Every other route returns `403` while `status` is `pending`. |
| GET | `/datasets` | any | List the organisation's datasets |
| POST | `/datasets` | admin, auditor | Multipart upload: `name` plus six CSVs named after their tables. Loaded with `COPY` in one transaction. Unknown files such as `labels.csv` are ignored. |
| POST | `/runs` | admin, auditor | Start an audit `{dataset_id, scope}`. Returns `202` and runs in the background. |
| GET | `/runs` | any | List runs (latest 100) with `dataset_name` and `findings_count` |
| GET | `/dashboard/audits` | any | Audits dashboard figures: runs this and last month, open findings, datasets, awaiting review, value flagged, findings by rule. Counts the latest run per dataset. |
| GET | `/runs/{id}` | any | Run with its agent steps |
| GET | `/runs/{id}/findings?status=` | any | Findings ordered by severity |
| POST | `/runs/{id}/resume` | admin, reviewer | Manual resume; `409` if findings are still pending |
| GET | `/findings/review-queue` | any | All `pending_review` findings in the organisation |
| POST | `/findings/{id}/review` | admin, reviewer | `{decision: approved or rejected, note}`. Reviewing the last pending finding resumes the run automatically. |
| GET | `/admin/users` | admin | Users: `id, email, role, status, requested_role, created_at` |
| PATCH | `/admin/users/{id}` | admin | Change a user's role. An admin cannot demote themselves. |
| POST | `/admin/users/{id}/approve` | admin | Set `status` to `active`, keeping the profile's role (the requested role unless an admin changed it). Returns the user, `404` if not in the organisation, idempotent. |

Interactive docs are served at `/docs` while the backend runs.

## 10. Frontend

| Route | Roles | Purpose |
|---|---|---|
| `/` | public | Landing page: what the system does, how it works, links to sign in |
| `/login` | public | Sign in or create an account |
| `/audits` | admin, auditor | Dashboard (key figures, findings by rule, recent runs) with a Start audit panel: import the CSVs, pick a dataset, run |
| `/runs/[id]` | any | Live agent steps, plan reason, findings, report |
| `/review` | admin, reviewer | Confirm or reject high-risk findings with a note |
| `/admin` | admin | Change user roles |

`components/Shell.tsx` redirects to `/login` without a session, loads `/me`,
filters the navigation by role, and blocks pages the role cannot use.
`lib/api.ts` attaches the JWT to every backend call. The run page subscribes to
Supabase Realtime for `agent_steps` inserts and `audit_runs` updates, and
reloads when either changes.

## 11. Synthetic data and evaluation

`data_gen/generate.py` (seeded, default 600 purchase orders) creates:

- 25 employees with role-based approval limits
- 60 vendors
- purchase orders, invoices, payments, and journal entries for 2025

All clean data is internally consistent. Payments happen on weekdays during
business hours, approvers are within their limits and differ from creators,
and amounts always have cents.

Each anomaly is injected into a different clean payment, so labels do not
overlap:

| Rule | Injected | How it is injected |
|---|---|---|
| duplicate_payment | 8 | Copy of a payment 1–5 days later |
| invoice_po_mismatch | 8 | Invoice inflated by 12–40% |
| segregation_of_duties | 8 | A manager creates and approves |
| approval_limit_breach | 8 | Approver's limit below the amount |
| off_hours_posting | 8 | Moved to Saturday or 22:00–04:59 |
| ghost_vendor | 5 | New vendor paid with no PO or invoice |
| unrecorded_payment | 6 | Journal entry removed |

`labels.csv` is the answer key. It is never uploaded, and the API ignores it if
it is included. `data_gen/evaluate.py` compares rule output with the labels and
reports precision and recall per rule. The current clean injections score
1.00 / 1.00. That is a correctness check, not an evaluation result; see the
roadmap.

## 12. Testing

| Test | What it proves |
|---|---|
| `backend/tests/test_workflow.py` | With an in-memory checkpointer and a fake store: the run pauses at `review_gate`, the number of findings equals the number of labels, resuming completes the run, rejected findings are counted, and "Paused" is logged once. |
| `data_gen/evaluate.py` | Rule precision and recall against the answer key. |
| Manual integration (verified during development) | Against real Postgres with the schema applied: upload, role checks (`401` and `403`), pause, early resume blocked with `409`, automatic resume on the last review, report generation, admin endpoints. |

The `Store` protocol is the seam that makes the graph testable without a
database. `build_graph(store, checkpointer, llm)` accepts any implementation.

## 13. Configuration and deployment

**Backend environment (`backend/.env`):**

| Variable | Required | Notes |
|---|---|---|
| `DATABASE_URL` | yes | Direct connection or session pooler on port 5432. The transaction pooler (6543) breaks the checkpointer. |
| `SUPABASE_URL` | yes | Used to find the JWKS endpoint |
| `SUPABASE_JWT_SECRET` | no | Only for legacy HS256 projects |
| `LLM_MODEL` | no | LangChain `init_chat_model` string, for example `groq:openai/gpt-oss-120b`. Unset means no LLM. |
| `GROQ_API_KEY` | with a `groq:` model | Without it the app logs a warning and runs with the deterministic fallbacks. |
| `CORS_ORIGINS` | no | Defaults to `["http://localhost:3000"]` |

**Frontend environment (`frontend/.env.local`):** `NEXT_PUBLIC_SUPABASE_URL`,
`NEXT_PUBLIC_SUPABASE_ANON_KEY` (the publishable key), and
`NEXT_PUBLIC_API_URL`.

**Deployment options.** The frontend can go on Vercel. The backend can run on
Render, Railway, or Fly.io as `uvicorn app.main:app`. Supabase stays as the
managed database. Background tasks run inside the API process, which is enough
at this scale (section 15 explains when to change it).

## 14. Key decisions

| Decision | Alternatives considered | Reason |
|---|---|---|
| Deterministic rules for detection | LLM-based anomaly spotting | Reproducible, explainable, defensible to an auditor, and measurable against labels |
| SQL and pandas for transaction data; embeddings only for policy text | Embedding ledger rows | Vector similarity is unreliable on numbers and IDs. Embeddings suit unstructured text. |
| LangGraph `interrupt()` with a Postgres checkpointer for review | Blocking `input()`, polling loops | Survives restarts, frees the process, and supports reviews that take days |
| Supabase Auth JWTs | Custom JWT issuer | Meets the proposal's JWT requirement with less code and fewer security risks |
| Role in `profiles`, not in JWT claims | Custom access-token hook | Role changes take effect immediately; simpler setup |
| FastAPI background tasks | Celery or RQ with a broker | No extra infrastructure for a prototype; the Store and services layers make swapping easy |
| One shared connection pool | Separate pools | `PostgresSaver` and the API need the same connection settings (`autocommit`, `dict_row`, `prepare_threshold=0`) |
| Findings stored in tables, not graph state | Findings in `AuditState` | Smaller checkpoints, and the UI and review queue read them directly |

## 15. Known limitations

- Background tasks run inside the API process. A crash during `detecting` marks
  nothing as failed, and the run stays in its last status. A worker queue with
  retries would fix this.
- Each run loads the whole dataset into pandas, which suits datasets up to
  roughly hundreds of thousands of rows. Larger data should push rules into SQL.
- All sign-ups join one demo organisation. Multi-organisation onboarding is not
  built.
- Rejected findings do not yet feed back into rule thresholds.
- Synthetic anomalies are clean, so the evaluation is optimistic.

## 16. Roadmap (final evaluation)

1. **Harder synthetic data.** Add near-misses: legitimate weekend postings,
   partial payments, variances within tolerance, and recurring identical
   subscriptions. This makes precision and recall meaningful.
2. **Compliance agent with RAG.** Embed policy documents into `policy_chunks`
   and add a node after `detector` that cites the policy clause each finding
   breaks.
3. **Statistical detection.** Benford's law on amounts and Isolation Forest on
   payment features. These produce confidence below 1.0, and uncertain findings
   go to review.
4. **Evaluation chapter.** Per-rule precision and recall, reviewer agreement,
   run latency, and an LLM versus no-LLM planner comparison.
5. **Report export.** A PDF of the report with finding evidence.
6. **Worker queue.** Move runs to a queue with retries and mark stuck runs as
   failed.
