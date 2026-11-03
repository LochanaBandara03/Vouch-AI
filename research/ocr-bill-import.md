# Research: OCR bill import

Written 2026-11-02. Research only; no project code was changed. Scratch probes live outside the repo.

## Question

How should Vouch AI let users upload bills (invoice and receipt images and PDFs), extract vendor,
number, dates, line items, totals, tax, currency, PO reference and bank details, have a person
correct them, and save them? It should be a standalone module now, with a clear seam to the
invoices, vendors and POs tables later.

A good answer works with no API key on a Windows CPU machine, installs with `uv` alone, has a
permissive licence, gives per-field confidence, checks the arithmetic deterministically, keeps a
human in charge of what gets saved, and can be measured on synthetic bills.

## Recommendation

Build a deterministic pipeline: **PDF text layer (pypdfium2), then RapidOCR (ONNX) for images and
scans, then a rule-based field parser and validator, then a human review screen.** Store the
original file in a private Supabase Storage bucket. Store everything else in Postgres.

An LLM is an optional step that fills empty or low-confidence fields from the OCR text. It may
only propose a value that is literally present in the OCR text (a grounding guard). Start with
the text model already configured (`LLM_MODEL`), not a vision model. Groq's only vision models
are in preview. A person confirms every bill before it counts.

## 1. What exists today (Verified, repo)

| Area | State | Consequence for bills |
|---|---|---|
| `supabase/schema.sql` `invoices` | `(dataset_id, invoice_id)` key, single `amount`, `invoice_number`, `po_id`, `vendor_id`, `invoice_date`. No currency, tax, lines or due date. | Bills need their own richer tables. Mapping to `invoices` loses tax, lines and currency. |
| `vendors` | `name`, `country`, `bank_account`, `created_at` | Matching seam: bank account, then normalised name |
| `services/tables.py` | CSV upload column map, `OPTIONAL_COLUMNS` | Not reused. Bills are not a CSV table. |
| `api/routes/datasets.py` | Multipart upload, one transaction, `org_id` on every row | Same pattern for `POST /bills` |
| `agents/llm.py` `get_llm()` | Returns `None` with no model or key: the fallback hook | Reuse for the optional LLM step |
| `rules/financial.py` `_invoice_key` | Normalises invoice numbers | Reuse later for duplicate checks against `invoices` |
| `core/config.py` | Only `supabase_publishable_key`; no service key | Storage needs a new backend-only secret |
| `supabase/migrations/` | 002 to 007 | The new migration is **008** |
| `data_gen/generate.py` | `COUNTRIES = US, UK, DE, IN, SG, AE`; vendors "Vendor N Ltd"; invoice numbers like `000535` | Synthetic bills can be rendered from generated invoices |
| `backend/uv.lock` | `pillow 12.3.0`, `onnxruntime 1.31.0`, `numpy`, `httpx` already resolved (transitive via fastembed/chromadb) | RapidOCR adds little: opencv-headless, shapely, pyclipper, omegaconf |
| `ROADMAP.md`, `plan.md` | No OCR or bill work planned. ROADMAP 2.2 says "deliberately does not add infrastructure". | This feature is new scope. Storage is new infrastructure, so the user should approve it (open question 1). |

## 2. Scratch tests run on this machine (Verified)

Scripts: `ocr_probe.py` and `ocr_degraded.py` in the session scratchpad. They were run with
`uv run --no-project --python 3.12 --with rapidocr --with onnxruntime --with pypdfium2 --with reportlab`,
so the project environment was untouched.

| Test | Result |
|---|---|
| Text-layer PDF (reportlab-rendered bill), pypdfium2 `get_text_range()` | 11 ms, text exact |
| Same page rendered at 200 dpi, RapidOCR 3.10.0 + onnxruntime 1.31.1, CPU | Install fine on Windows. 1.9 to 2.7 s per A4 page, 34 boxes, box scores 0.93 to 1.00. Total, tax, invoice no., PO, IBAN all read. |
| "Phone photo" degradation (150 dpi, 3 degree rotation, blur 1.2, JPEG q35) | 2.3 s. Every amount, date, number and PO read correctly. **Spaces were dropped**: `InvoiceNo:000535`, `PO Ref:PO00811`, `VAT15%:670.53`, `IBAN AE07 03312345 ...`. |
| Model files | `PP-OCRv6_det_small.onnx`, `PP-OCRv6_rec_small.onnx`, `ch_ppocr_mobile_v2.0_cls_mobile.onnx` under the package's `models/`. RapidOCR's `requires` list does **not** include onnxruntime, so it must be added explicitly. |

What this shows, and what it does not. Clean synthetic layouts are easy. The parser must match
labels and IBANs with whitespace removed. Nothing here measures real-world bills. That needs the
generator's degraded tier (section 7) and ideally a public receipt set.

## 3. Options compared

| Approach | Fit with repo rules | Cost | Risk |
|---|---|---|---|
| **A. Smallest: text-layer PDFs only + rule parser + manual entry form** | Fully deterministic, no new heavy deps (`pypdfium2` only) | ~1 MB dep; 10 ms per page | Scans and photos (most receipts) get no extraction; the user types everything |
| **B. Recommended: A + RapidOCR for images/scans + validator + review; optional grounded text-LLM fill** | Deterministic path works with no key; LLM only proposes, is grounded, and a human confirms; local, free, Apache-2.0 | onnxruntime already in lock; ~2 s per page CPU; LLM fill about $0.0007 per bill on `gpt-oss-120b` (estimate below) | Rule parser is brittle on unusual layouts, which drives `needs_review` rate. Mitigated by the review screen and the LLM fill. |
| **C. Vision-LLM first (Groq `qwen/qwen3.8-27b`), B as fallback** | Allowed only with fallback; sends whole bill images, including bank details, to a third party | About $0.005 per page; 30 RPM / 1K RPD on the Developer plan; 3 images per request | Preview model: "may be discontinued at short notice". Groq shut down Llama 4 Scout (its previous vision model) on 2026-07-17. Hallucinated values look plausible. |
| **D. Local document-AI: Docling, Donut (CORD), LayoutLMv3, docTR, EasyOCR** | Deterministic, but heavy | PyTorch on CPU (docTR, EasyOCR are PyTorch-based); slow; Donut/LayoutLM need fine-tuning for invoices | LayoutLMv3 is **CC BY-NC-SA 4.0 (non-commercial)**, which conflicts with a product someone pays for. Donut is fine-tuned on receipts (CORD), not invoices. Docling outputs document structure, not invoice fields, so the parser is still needed. |

Engine-level notes:

| Library | Licence | Windows install | Verdict |
|---|---|---|---|
| RapidOCR 3.10.0 (PP-OCR models on ONNX) | Apache-2.0 code and models | `uv add`, wheels, ran here | **Use** |
| Tesseract 5.5.3 + pytesseract | Apache-2.0 | Separate `.exe` installer (UB Mannheim), PATH handling, an apt package on deploy; not uv-installable | Fallback engine only if RapidOCR fails on a layout class |
| PaddleOCR (full) | Apache-2.0 | Needs paddlepaddle, heavy | Same models as RapidOCR; no gain |
| docTR | Apache-2.0 | PyTorch, Python 3.11+ | Heavier; KIE needs training |
| EasyOCR | Apache-2.0 | Install torch first on Windows | Heavier; no benefit shown for invoices |
| pypdfium2 5.14.0 | Apache-2.0 / BSD-3 | win_amd64 wheels | **Use** for text layer and page rendering |
| PyMuPDF 2.0 | **AGPL-3.0** or commercial | wheels | Avoid: AGPL |
| pdfplumber | MIT (Assumed) | pure Python | Optional later for text-layer tables; pypdfium2 suffices first |

## 4. Proposed design (option B)

### 4.1 Pipeline

```
upload -> sniff type by magic bytes, size/page limits, sha256 (duplicate file check per org)
       -> store original in Storage at bills/{org_id}/{document_id}/original.{ext}
       -> per page: text layer (pypdfium2) if >= ~30 chars, else render 200 dpi -> RapidOCR
       -> tokens [{page, text, score, bbox, source}] -> group into lines by y overlap
       -> rule parser -> fields with confidence + source
       -> (optional) LLM fills empty / low-confidence fields; grounding guard
       -> validator -> checks
       -> status needs_review -> human edits (logged) -> confirm
```

It runs as a FastAPI `BackgroundTasks` job, like runs. Status lives in the DB, and a
`reextract` endpoint recovers stuck documents. This shares the known limitation in
ARCHITECTURE 15: a crash leaves the status stale.

### 4.2 Deterministic parser (`bills/parse.py`)

- Matching is whitespace- and case-insensitive (scratch test showed dropped spaces).
- **Labels:** invoice no. (`invoice no|inv #|bill no|invoice number`), date, due date, PO (`PO ref|purchase order|PO\s*#` plus pattern `PO\d+`), subtotal, tax/VAT/GST, total/amount due, currency, IBAN/account/SWIFT.
- **Amounts:** handle `1,234.56` and `1.234,56`. Take the right-most amount on a total line. The total is also the largest amount near a total keyword.
- **Line items:** rows with a description and 2 to 3 numbers where `qty x unit ~= amount` (tolerance 0.01). The arithmetic match is itself the evidence.
- **Vendor:** top-of-page block, first line not matching a keyword. Medium confidence only. Matching to the vendor master happens later (4.8).
- **Currency:** ISO 4217 code if present. Map symbols, but `$` is ambiguous, so fall back to vendor country and flag it.

### 4.3 Field confidence (no LLM self-scores)

`confidence = ocr_score(min over the value's tokens) x method_weight x check_factor`

- `method_weight`: text layer 1.0; label-anchored OCR 0.95; positional heuristic 0.7; LLM grounded 0.6.
- `check_factor`: 1.0 if a validator check that uses the field passes, 0.5 if one fails.
- Below 0.8 is highlighted in the UI. Fields are stored as `{value, confidence, source, page, bbox}`.

### 4.4 Validator (`bills/validate.py`). Checks, not findings

These follow the data-integrity-gate idea in ROADMAP B. They are data-quality results and never
findings.

| Check | Blocking? |
|---|---|
| `sum(lines) = subtotal` within 0.01 x lines | warn |
| `subtotal + tax = total` within 0.01 | **block** |
| Tax / subtotal near a known rate for the vendor country (configurable table) | warn |
| Date parses; DD/MM vs MM/DD ambiguity (both parts <= 12) resolved by country, else flagged | block if unparsed, warn if ambiguous |
| Date not in the future, not older than N years | warn |
| Currency is ISO 4217 | block if missing |
| IBAN mod-97 checksum (ISO 13616) when an IBAN is present | warn |
| Required fields present: invoice number, date, total, currency | block |
| Same sha256 or same `_invoice_key(number)` + vendor + total already in `bills` for the org | warn (possible duplicate) |

A bill cannot be confirmed while a blocking check fails unless a note explains the override.
That mirrors the review-note pattern.

### 4.5 Optional LLM step (`bills/llm_extract.py`)

- Uses `get_llm(settings.llm_model, groq_api_key)` with structured output (Groq lists strict
  `json_schema` support for `gpt-oss-120b` and `qwen/qwen3.8-27b`). The input is the OCR lines
  text, not the image.
- It runs only for fields the parser left empty or below 0.8.
- **Grounding guard**, like the reporter's numbers guard: a proposed string must occur in the
  normalised OCR text, and a proposed amount must equal a parsed amount token. If it fails the
  guard, the proposal is dropped and logged.
- It never overrides a parser value whose checks pass. If there is no LLM, an error or a timeout,
  the parser result stands.
- Estimate (Assumed token counts: ~2,500 in, ~600 out) at $0.15 / $0.60 per 1M: **about $0.0007
  per bill**.
- A vision model (`BILL_VISION_MODEL`, e.g. `groq:qwen/qwen3.8-27b`) is a phase-3 experiment only.
  Groq counts each image as 2,048 tokens and allows at most 3 images and 20 MB per request, so
  that is about $0.005 per page. Enable it only if `evaluate_bills.py` shows a gain on the
  degraded tier with zero ungrounded values.

### 4.6 Storage of originals

Recommended: a **private Supabase Storage bucket `bills`**. Only the backend accesses it, through
the Storage REST API with `httpx` and a new `SUPABASE_SERVICE_ROLE_KEY`. Supabase docs say the
service key bypasses RLS and belongs only on trusted servers. There are no `storage.objects`
policies, so the browser cannot list or read the bucket. The UI gets the file through
`GET /bills/{id}/file`, which checks `org_id`. The free plan caps files at 50 MB; set a bucket
limit around 10 MB.

Put it behind a `FileStore` protocol (`SupabaseFileStore`, `LocalFileStore` for tests and
offline dev), matching the `Store` seam. Postgres keeps the path, sha256, size and mime type, so
the database stays the source of truth for metadata.

Alternative: `bytea` in Postgres. It needs no new secret, but it bloats the DB (the free DB size
is limited; Assumed 500 MB) and backups. Acceptable only for a demo.

### 4.7 Schema (migration `008_bill_import.sql`, mirrored in `schema.sql`)

```
bill_documents  id, org_id, file_path, file_name, mime_type, size_bytes, sha256, page_count,
                status check in (uploaded, extracting, needs_review, confirmed, rejected, failed),
                error, created_by, created_at, updated_at;  unique (org_id, sha256)
bill_extractions  id, document_id, org_id, extractor_version, method (text_layer|ocr|mixed),
                  llm_model null, tokens jsonb, proposed jsonb, checks jsonb, ms, created_at
                  -- append-only: every machine attempt is kept
bills           id, document_id unique, org_id, vendor_name, vendor_tax_id, invoice_number,
                invoice_date date, due_date date, currency char(3), subtotal numeric,
                tax_amount numeric, total numeric, po_reference, bank_iban, bank_account,
                bank_swift, field_meta jsonb (confidence/source/bbox per field), checks jsonb,
                -- integration seam, all nullable, filled later:
                matched_dataset_id uuid, matched_vendor_id text, matched_po_id text,
                confirmed_by, confirmed_at
bill_lines      bill_id, org_id, line_no, description, quantity, unit_price, amount, tax_rate
bill_edits      id, bill_id, org_id, field, old_value jsonb, new_value jsonb, edited_by, edited_at
                -- append-only audit trail of human corrections
```

RLS is enabled on all five tables. Bills carry bank details and amounts (raw financial data), so
per CLAUDE.md they get **no browser policies**, and every read goes through the API with `org_id`.
Add `org_read` on `bill_documents` only if Realtime status updates are wanted (open question 4).
Index `bills (org_id, invoice_number)` and `bill_documents (org_id, status)`.

### 4.8 API (`api/routes/bills.py`)

| Method | Path | Roles | Purpose |
|---|---|---|---|
| POST | `/bills` | admin, auditor | Multipart, 1 to 20 files. Returns `202` and the document ids; extraction runs in the background. A duplicate sha256 returns the existing id. |
| GET | `/bills?status=` | any | List with status, vendor, total, min confidence, blocking-check count |
| GET | `/bills/{id}` | any | Document, current fields with meta, lines, checks, edits, latest extraction summary |
| GET | `/bills/{id}/file` | any | Streams the original (org-scoped) |
| GET | `/bills/{id}/pages/{n}` | any | Rendered PNG for the bbox overlay (phase 2) |
| PATCH | `/bills/{id}` | admin, auditor | Field and line corrections. Re-runs the validator, writes `bill_edits`, sets `source = human`, `confidence = 1.0`. |
| POST | `/bills/{id}/confirm` | admin, auditor (or reviewer: open question 3) | `needs_review -> confirmed`; blocked by failing checks unless `override_note` |
| POST | `/bills/{id}/reject` | same | Not a bill / unreadable |
| POST | `/bills/{id}/reextract` | admin, auditor | New extraction row (e.g. after enabling the LLM). Does not overwrite human edits. |
| DELETE | `/bills/{id}` | admin | Removes the rows and the stored file |

Status moves are checked in a small `bills/lifecycle.py`, mirroring `services/lifecycle.py`.

### 4.9 Frontend

- `/bills` (admin, auditor): drag-and-drop upload, list with status badges, polling while
  `extracting`.
- `/bills/[id]`: original on the left (PDF or image fetched as a blob with the JWT; boxes drawn
  from `bbox` on the rendered page), form on the right. Fields get confidence chips (below 0.8
  highlighted). The lines table is editable. The checks list shows block and warn. Buttons:
  Confirm, Reject, Re-extract.
- Add the nav entry in `components/Shell.tsx`, and types and calls in `lib/api.ts` (`FormData`
  is already supported by `request`).

### 4.10 Integration seam (later, not now)

- **Vendor match:** `bank_iban/bank_account = vendors.bank_account`, then normalised name. Record
  the method.
- **PO match:** `po_reference = purchase_orders.po_id`.
- **Duplicate check against `invoices`:** `_invoice_key(invoice_number)` + vendor.
- **Promotion:** confirmed bills become `invoices` rows in a chosen dataset (or a new "Bills
  import" dataset): `invoice_number`, `po_id`, `vendor_id`, `invoice_date`, and `amount` taken
  from total or subtotal (open question 2).
- Only human-confirmed bills can be promoted, so no LLM-proposed value reaches a rule
  unconfirmed. Any new check, such as "bill bank account differs from vendor master", must be a
  rule in `rules/financial.py`, with the usual explain template, generator injection and labels,
  DATASET.md row and `evaluate.py` run.

## 5. Constraint check

| Constraint | How B meets it |
|---|---|
| Rules find, agents reason | The bills module creates no findings. Validator results are checks. The LLM only proposes grounded field values; a human confirms. |
| Deterministic fallback | The whole path (text layer, OCR, parser, validator) runs with no key. The LLM step is skipped when `get_llm` returns `None`. |
| Local, free embeddings | No embeddings are needed |
| Groq as provider | Text model by default; vision only as a measured experiment (preview-only models) |
| DB is source of truth | Status, extractions, fields and edits are in Postgres. Only file bytes are in Storage. |
| `org_id` scoping and RLS | Every table carries `org_id`. No browser policies on financial bill tables. Storage path prefixed by `org_id`, bucket private, no storage policies. |
| Port 5432 | Unchanged |
| uv, Windows, CPU | Verified: RapidOCR + onnxruntime + pypdfium2 install and run via uv on this machine |

## 6. Proposed plan

**Phase 0: harness first (ai-engineer, S to M)**
1. `cd backend && uv add --dev reportlab` (BSD licence: Assumed, check before adding).
2. `data_gen/bills.py`: reads a generated dataset (`build()`), picks N invoices, and renders bills.
   - Line items sum to the net amount. Tax by vendor country uses an illustrative rate table.
     Currency by country: US USD, UK GBP, DE EUR, IN INR, SG SGD, AE AED.
   - 3 to 4 seeded templates vary labels, date formats and column order.
   - Three tiers: text-layer PDF, clean 200 dpi image, degraded image (rotation, blur, JPEG,
     noise, scanned-only PDF).
   - Writes private `bills_truth.jsonl`.
   - Planted bill problems: totals that do not add up, missing PO, bank account different from
     the vendor master, the same bill re-uploaded, a re-keyed number.
3. `data_gen/evaluate_bills.py`: per-field exact-match accuracy by tier, line-item F1, check
   precision and recall on planted problems, `needs_review` rate, latency p50/p95, ungrounded-LLM
   count, and with-LLM vs no-LLM.

**Phase 1: backend core (ai-engineer for `bills/`, backend-developer for storage, routes, migration; M to L)**
1. `cd backend && uv add rapidocr onnxruntime pypdfium2` (onnxruntime explicit because RapidOCR
   does not declare it).
2. New package `backend/app/bills/`: `ingest.py`, `ocr.py` (lazy RapidOCR engine plus a
   `python -m app.bills.ocr --warmup` to fetch and cache models), `layout.py`, `parse.py`,
   `validate.py`, `llm_extract.py`, `lifecycle.py`, `storage.py` (`FileStore`), `service.py`.
3. `core/config.py`: `supabase_service_role_key`, `bills_bucket="bills"`, `bill_store="supabase"|"local"`,
   `bill_max_mb=10`, `bill_max_pages=10`, `bill_llm=False`.
4. `supabase/migrations/008_bill_import.sql` plus `schema.sql`. Create the private bucket by hand
   in the dashboard and record that in README.
5. `api/routes/bills.py`; register in `main.py`.
6. Tests (fakes, no DB): `tests/test_bill_parse.py` (labels with and without spaces, both number
   formats, date ambiguity, IBAN checksum), `test_bill_validate.py`, `test_bill_llm_guard.py`
   (fake LLM proposing ungrounded values is rejected; no LLM gives the parser result),
   `test_bill_service.py` (fake store and `LocalFileStore`, status transitions, re-extract keeps
   human edits). OCR tests run on 2 to 3 tiny generated PNGs and are marked slow if needed.
7. Docs: ARCHITECTURE (new section and API rows), CLAUDE.md layout and commands, README env vars.

**Phase 2: frontend (frontend-developer, M):** `/bills`, `/bills/[id]`, `Shell.tsx` nav,
`lib/api.ts`.

**Phase 3: LLM fill and vision experiment (ai-engineer, S to M):** turn on `bill_llm`, then
compare in `evaluate_bills.py`. Try `BILL_VISION_MODEL` on the degraded tier only.

**Phase 4: integration (later):** matching, duplicate check, promotion (4.10); any new rule goes
through the full rule loop.

**Success measures (targets to confirm with the user):** text-layer tier at least 0.99 exact match
on header fields; degraded tier at least 0.95 on total, number and date; planted arithmetic errors
recall 1.00; zero ungrounded LLM values saved; p95 under 5 s per page on this machine.
`evaluate.py` numbers unchanged, since no rule changes.

**Verification (CLAUDE.md):** `uv run pytest`; `uv run python ../data_gen/evaluate.py`
(unchanged); `uv run python ../data_gen/evaluate_bills.py`; `npx tsc --noEmit` for the frontend,
stating it was not seen in a browser.

Not covered by tests until run against real Supabase: migration 008, the Storage upload and
download with the service key, the `bill_edits` writes, and RLS denying browser reads.

## 7. Risks

- **Synthetic optimism.** Generated templates are far easier than real bills, as the scratch test
  shows. Report tiers separately. Optionally sanity-check on a public set, e.g. SROIE (ICDAR 2019)
  or CORD (licences Assumed; check before use, and keep the data out of the repo).
- **Layout brittleness** of the rule parser raises the `needs_review` rate. The review screen is
  the safety net; the LLM fill is the improvement lever.
- **Date ambiguity** (07/12/2024). It is resolved by vendor country, otherwise flagged; never
  guessed silently.
- **Gross vs net.** The PO comparison rule (5% tolerance) will fire on every bill if bill totals
  include VAT and POs are net (open question 2).
- **Multi-currency.** The rules assume one currency. Promotion must reject or convert foreign
  currency bills.
- **Groq vision churn.** The preview models can disappear (Llama 4 Scout was shut down 2026-07-17).
- **Privacy.** Any LLM step sends bank details and amounts to Groq.
- **CPU load.** About 2 s per page in the API process. Cap pages and files per upload; a worker
  queue (ROADMAP item 6) is the long-term fix.
- **Hostile files.** Sniff magic bytes, ignore the extension, cap pixels (Pillow decompression
  bomb guard), use a uuid storage key rather than the user's file name, and only render PDFs with
  pdfium.
- **Model fetch.** RapidOCR model files must be present on each machine (warm-up command). Whether
  the wheel bundles them or downloads them on first use was not settled.

## 8. Open questions for the user

1. **Storage:** is Supabase Storage plus a backend service-role key acceptable (new
   infrastructure and secret), or should originals go in Postgres `bytea` for the prototype?
2. **Gross or net:** when bills are later promoted, should `invoices.amount` be the total
   including tax or the subtotal? This decides whether `invoice_po_mismatch` stays usable.
3. **Who confirms bills:** auditors (who upload) or reviewers (separation of duties)? An audit
   product arguably wants uploader is not equal to confirmer.
4. **Live status:** Realtime on `bill_documents` (needs an `org_read` policy) or simple polling?
5. **LLM and privacy:** may bill text, including bank details, go to Groq at all? If not, phase 3
   is dropped or the bank fields are masked before the call.
6. **Inputs:** PDF, PNG and JPEG only, or also HEIC (iPhone photos) and multi-bill PDFs?

## 9. Sources

External:

- Groq vision docs: `qwen/qwen3.8-27b` (3 images, 2,048 tokens per image, JSON mode, tool use), `meta-models/muse-spark-open` limited preview, 20 MB URL limit. https://console.groq.com/docs/vision (Verified)
- Groq models: `qwen/qwen3.8-27b` preview at $0.80 / $4.00 per 1M; `gpt-oss-120b` production at $0.15 / $0.60; preview models "may be discontinued". https://console.groq.com/docs/models (Verified)
- Groq deprecations: Llama 4 Scout shut down 07/17/26, Maverick 03/09/26, Llama 3.2 vision 04/14/25. https://console.groq.com/docs/deprecations (Verified)
- Groq structured outputs: strict mode for `gpt-oss-20b/120b`, `qwen/qwen3.8-27b`, `muse-spark-open` (the page is internally inconsistent). https://console.groq.com/docs/structured-outputs (Verified)
- Groq rate limits: Developer plan 30 RPM / 1K RPD / 8K TPM for qwen3.8-27b and gpt-oss-120b; free-plan figures not read. https://console.groq.com/docs/rate-limits (Verified, partial)
- RapidOCR 3.10.0, Apache-2.0, Python 3.8 to 3.13. https://pypi.org/project/rapidocr/ (Verified). Models derived from PaddleOCR, Apache-2.0; engines ONNX Runtime, OpenVINO and others. https://github.com/RapidAI/RapidOCR (Verified)
- onnxruntime 1.31.1, MIT, cp312/cp313 win_amd64 wheels. https://pypi.org/project/onnxruntime/ (Verified)
- pypdfium2 5.14.0, Apache-2.0/BSD-3, Windows wheels, text extraction and rendering. https://pypi.org/project/pypdfium2/ (Verified)
- PyMuPDF 2.0, AGPL-3.0 or Artifex commercial. https://pypi.org/project/PyMuPDF/ (Verified)
- Tesseract 5.5.3 Windows installer, PATH option removed. https://github.com/UB-Mannheim/tesseract/wiki (Verified)
- docTR: Apache-2.0, PyTorch, Python 3.11+, KIE predictor. https://github.com/mindee/doctr (Verified)
- EasyOCR: Apache-2.0, PyTorch, install torch first on Windows. https://github.com/JaidedAI/EasyOCR (Verified)
- Docling: MIT code, model licences separate, runs on Windows; OCR engine list and PyTorch dependency not confirmed (docs fetch failed). https://github.com/docling-project/docling (Verified for licence; rest Assumed)
- LayoutLMv3 base: CC BY-NC-SA 4.0. https://huggingface.co/microsoft/layoutlmv3-base (Verified)
- Donut CORD-v2: MIT, fine-tuned on CORD, Swin + BART. https://huggingface.co/naver-clova-ix/donut-base-finetuned-cord-v2 (Verified)
- Supabase Storage access control: storage policies via RLS on `storage.objects`, service key bypasses RLS. https://supabase.com/docs/guides/storage/security/access-control (Verified)
- Supabase file limits: Free plan at most 50 MB per file; per-bucket limits. https://supabase.com/docs/guides/storage/uploads/file-limits (Verified)
- Assumed, not checked this session: reportlab BSD licence; pdfplumber MIT; Supabase free DB size; Storage REST path `POST /storage/v1/object/{bucket}/{path}`; SROIE and CORD licences; ISO 13616 IBAN mod-97 (well known, but not re-read).

Repo files (all Verified): `CLAUDE.md`, `ARCHITECTURE.md`, `DATASET.md`, `ROADMAP.md`,
`supabase/schema.sql`, `supabase/migrations/`, `backend/pyproject.toml`, `backend/uv.lock`,
`backend/app/services/tables.py`, `backend/app/services/store.py`,
`backend/app/api/routes/datasets.py`, `backend/app/agents/llm.py`, `backend/app/core/config.py`,
`backend/app/rules/financial.py` (`_invoice_key`), `data_gen/generate.py`, `frontend/lib/api.ts`,
`frontend/package.json`.

Scratch probes (Verified, run 2026-11-02 on this machine):
`C:\Users\locha\AppData\Local\Temp\claude\c--Users-locha-Desktop-Working-Materials-Academic-Projects-Vouch-AI\2b467ff1-3fb8-47f5-9d0e-fb1bc72e37d0\scratchpad\ocr_probe.py`,
`...\scratchpad\ocr_degraded.py`.
