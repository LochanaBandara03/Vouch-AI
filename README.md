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
| `duplicate_payment` | Same vendor and amount within 7 days, one invoice paid twice, or re-keyed under a varied number | high |
| `segregation_of_duties` | Creator and approver are the same person | high |
| `approval_limit_breach` | Amount above the approver's limit | high |
| `ghost_vendor` | Payment to a vendor with no purchase orders | high |
| `invoice_po_mismatch` | Invoice more than 5% away from its PO | medium |
| `unrecorded_payment` | Payment with no journal entry | medium |
| `off_hours_posting` | Journal posted at a weekend or 22:00 to 04:59 | low |
| `split_payment` | Payments within 7 days that each fit the approver's limit but together exceed it | high |
| `round_amount` | Whole-thousand payment of 5,000 or more that is not a recurring charge | low |
| `bank_change_before_payment` | Payment within 3 days after the vendor's bank details changed | high |
| `approval_log_mismatch` | Approval missing from the system log or logged under someone else | medium |
| `approval_after_payment` | Approval logged after the payment was made | medium |
| `employee_vendor_match` | Paid vendor whose bank account is also an employee's | high |
| `payment_outlier` | Statistical outlier (Isolation Forest, confidence below 1.0, needs 300 payments) | medium |

High-severity findings require review. To add a rule, see
[the ai-engineer skill](.claude/skills/ai-engineer/SKILL.md).

### Policy citations

`policies/company_policies.md` is a procure-to-pay control policy with 94 clauses across eleven
sections, about 4,300 words. 57 of the clauses are tied to a rule. Each clause that a rule tests lists that rule on a `Rules:` line. Clauses that test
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

The first account to sign up becomes `admin`. Later accounts choose `auditor` or `reviewer` and wait until an admin
approves them on the Admin page.

## Quick start

Prerequisites: [uv](https://docs.astral.sh/uv/), Node.js 20+, and a Supabase project.

**1. Supabase.** Create a project, then run [supabase/schema.sql](supabase/schema.sql) in the
SQL editor. In Authentication, Providers, Email, turn off email confirmation for local demos.
If the project already exists, instead run each file in [supabase/migrations/](supabase/migrations/)
that it has not had yet, in order. `011_require_approval.sql` turns admin approval on, so every existing
project needs it; accounts created before it stay active.

**2. Backend.**

```
cd backend
cp .env.example .env        # fill in the values below
uv sync
uv run python -m app.agents.compliance    # build the policy index, once per machine
uv run python -m app.bills.ocr --warmup   # optional: pre-cache RapidOCR ONNX models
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
| `BILLS_DIR` | no | Local directory for uploaded invoice PDFs/images. Defaults to `data/bills` inside `backend/`. |
| `BILL_MAX_MB` | no | Max file size in MB per uploaded invoice. Defaults to `10`. |
| `BILL_MAX_PAGES` | no | Max pages per uploaded invoice PDF. Defaults to `10`. |
| `BILL_LLM` | no | Enable optional grounded LLM fill for missing/low-confidence OCR fields (`true`/`false`, default `true` when `LLM_MODEL` and `GROQ_API_KEY` are set). |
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

## Dataset files

`data_gen/` holds three folders with the same nine CSV files and the same columns. They
differ only in size. The demo uses `out`.

| Folder | Purchase orders | Labels | Negatives |
|---|---|---|---|
| `out` | 822 | 51 | 120 |
| `out_small` | 258 | 25 | 33 |
| `out_large` | 2,527 | 153 | 163 |

### What each file teaches

The six business tables are what an audit reads. The audit uses them to find the
anomalies. The last two files are the answer key and are never uploaded.

| File | Rows in `out` | What it holds | What it teaches the audit |
|---|---|---|---|
| `employees.csv` | 25 | Staff with department, role and `approval_limit` | Who may approve how much. `approval_limit_breach` and `segregation_of_duties` compare against these limits. |
| `vendors.csv` | 65 | Suppliers with country, bank account and creation date | The vendor master list. `ghost_vendor` flags a payment to a vendor that has no purchase order. |
| `purchase_orders.csv` | 822 | One order per row: vendor, creator, amount, date | The approved amount. `invoice_po_mismatch` checks each invoice against its order. |
| `invoices.csv` | 822 | Invoices linked to a PO and a vendor | The billed amount. Invoices more than 5% away from the PO are flagged. |
| `payments.csv` | 853 | Payments linked to an invoice, with `created_by` and `approved_by` | The core table. It drives `duplicate_payment` (same vendor and amount within 7 days), `segregation_of_duties` (creator equals approver), `approval_limit_breach` and `ghost_vendor`. |
| `journal_entries.csv` | 847 | Ledger lines for each payment, with `posted_at` and `posted_by` | Whether a payment reached the books. `unrecorded_payment` flags a payment with no entry. `off_hours_posting` checks posting time. There are 6 fewer rows than payments, which are the planted unrecorded payments. |
| `audit_logs.csv` | 1,736 | The system activity log: who did what, when, on which record | Reconciliation against the records. `approval_log_mismatch`, `bank_change_before_payment` and `approval_after_payment` read it. |
| `labels.csv` | 51 | Planted anomalies: rule, record ID, note | The answer key. `evaluate.py` uses it to compute precision and recall per rule. The upload endpoint ignores it. |
| `negatives.csv` | 120 | Legitimate records that look suspicious, marked `expected = clean` | Where the rules must not fire. `evaluate.py --hard` uses it to show how each rule handles look-alikes. |

`labels.csv` in `out` plants these cases (the table shows the first seven rules; see
[DATASET.md](DATASET.md) for the rest):

| Rule | Labels | Planted case |
|---|---|---|
| `duplicate_payment` | 8 | A copy of an earlier payment |
| `invoice_po_mismatch` | 8 | An invoice 8 to 35% above its PO |
| `segregation_of_duties` | 8 | A manager created and approved the same payment |
| `approval_limit_breach` | 8 | An approver whose limit is below the amount |
| `off_hours_posting` | 8 | A journal posted at a weekend or between 22:00 and 04:59 |
| `ghost_vendor` | 5 | A payment to a recent vendor with no PO or invoice |
| `unrecorded_payment` | 6 | A payment with no ledger entry |

`negatives.csv` in `out` holds the legitimate look-alikes the rules must leave alone:

| Kind | Rows | Why it looks suspicious |
|---|---|---|
| `within_tolerance_variance` | 40 | Invoice 3 to 4% over the PO, inside the 5% tolerance |
| `instalments` | 30 | One invoice paid in parts, approved within the limit |
| `at_limit_approvals` | 12 | Amount equals the approver's limit exactly |
| `recurring_rent` | 12 | Exact 12,000.00 payment, round but repeating |
| `month_end_weekend_postings` | 16 | Weekend posting made by Finance at close |
| `repeat_orders` | 10 | Same vendor and amount within days on different invoices |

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
uv run pytest tests/test_bills.py -v       # bulk PDF/image OCR, parser, validator, LLM guard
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
  bills/                   bulk PDF/image OCR, parser, validator, grounded LLM fill, storage, dataset promotion
  rules/                   rule catalogue and run_rules()
  agents/                  graph, planner, compliance (policy citations), reporter, explanations, LLM loader
  services/                Store (Postgres access), policy_index (Chroma), run start / resume, upload tables
  api/routes/              datasets, bills, runs, findings, dashboard, admin
backend/data/chroma/       policy index (generated, git-ignored)
backend/data/bills/        uploaded invoice PDFs/images (local store, git-ignored)
backend/tests/             workflow, agents, compliance, bills OCR, data creator and role request tests
frontend/app/              landing, login, audits, bills, bills/[id], runs/[id], review, admin
frontend/components/       Shell (auth gate and nav), badges, agent pipeline, reports, policy chips
frontend/lib/              Supabase client, typed API client
.claude/                   project skills and agents for frontend, backend and AI work
```

## Known limitations

- Audits run inside the API process, one process per database. A restart marks an unfinished run as
  failed; start it again.
- Each run loads the whole dataset into pandas, which suits up to hundreds of thousands of rows.
- All sign-ups join one demo organisation. Multi-organisation onboarding is not built.
- Bulk bill confirmation and dataset promotion write one row at a time, so large batches are slow.
- Each page remounts the app frame, so moving between pages briefly shows a loading state, and the
  run page fetches some data twice.
- A rejected file in a multi-file bill upload can leave earlier files stuck as `uploaded`; a restart
  during extraction leaves a bill `extracting`.
- A file name with non-Latin characters breaks that bill's file view.
- Several list screens do not tell "still loading" from "nothing here", and two controls on the
  Bills page are hard to use with a keyboard or screen reader.
- Rejected findings do not change rule thresholds. Suppressions cover `round_amount` and
  repeat-order `duplicate_payment` only.
- The policy index lives on the machine that ran the ingest. Each machine needs its own ingest.
- The report text does not yet mention the cited clauses.

## Roadmap

1. Reporter cites the policy clauses in the executive summary.
2. Compliance evaluation: check whether the cited clause matches a labelled one.
3. Evaluation chapter: per-rule precision and recall, reviewer agreement, latency, LLM versus no-LLM planner.
4. PDF report export with evidence.
5. Worker queue with retries.

## Working on this repo with Claude Code

[CLAUDE.md](CLAUDE.md) holds the project rules. Three specialist agents and matching skills
live in `.claude/`: `frontend-developer`, `backend-developer` and `ai-engineer`.
