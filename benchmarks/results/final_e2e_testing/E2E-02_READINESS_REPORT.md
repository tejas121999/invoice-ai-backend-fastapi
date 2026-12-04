# E2E-02 Invoice Workflow Readiness and Defect Investigation

**Verdict: PARTIALLY COMPLETED — isolated defect reproduced; live workflow not executed.** All seven E2E-02 acceptance scenarios remain NOT EXECUTED in the unchanged [scenario register](e2e_test_scenarios.csv). No correction or live write is authorized by this report.

## 1. Approved scenario review

| Scenario | Objective / preconditions | Persistent effects if later executed | E2E-02 status |
|---|---|---|---|
| E2E-02-01 | Upload two approved SRC-02 instances after hash verification and authorization | Two uploaded files, two invoice records and CREATE audits | NOT EXECUTED |
| E2E-02-02 | Process both; inspect extraction, raw text, confidence and status | Extraction rows/updates, invoice raw text and status, PROCESS and status audits; failure may persist FAILED state | NOT EXECUTED |
| E2E-02-03 | Correct and save independent ground-truth fields, including vendor and date, regardless of confidence | Reviewed JSON, scalar fields, reviewer/timestamps, status, payment summary and REVIEW/status audits | NOT EXECUTED |
| E2E-02-04 | Reload and compare displayed review with saved JSON/scalars; do not re-save stale fields | Read only, provided no save or reprocess occurs | NOT EXECUTED; mocked initialization failure reproduced |
| E2E-02-05 | Compare history/dashboard status with actual invoice state and baseline | Read only | NOT EXECUTED |
| E2E-02-06 | Check required fields, due-date order and subtotal/tax/total validation | Expected rejection has no business write; submitting an unexpectedly valid review can write | NOT EXECUTED |
| E2E-02-07 | Reject unsupported selection locally and observe a missing-invoice/result error | Local selection and non-existent ID lookup should not write; deliberately failing a real processing operation may persist FAILED state/audit | NOT EXECUTED |

All live operations require an approved target, authenticated operator and safe evidence handling; persistent writes additionally require explicit authorization. The isolated test below verifies only UI behavior with mocks, not database persistence, OCR or any live scenario.

## 2. Source investigation

- The [invoice result endpoint](../../../app/routers/invoice_router.py) returns `fields` from `extractedFieldsJson`, separately returns `reviewedFieldsJson`, and exposes `isReviewed` and confidence. The [Angular API service](../../../../invoice-ai-frontend/src/app/services/invoice-api.service.ts) `getInvoiceResult` / `normalizeInvoiceResult` retains these separate values.
- On initialization, [InvoiceReviewPageComponent](../../../../invoice-ai-frontend/src/app/invoice-review/components/invoice-review-page/invoice-review-page.component.ts) lines 146–169 fetches the result, merges fields, and patches the form. `mergeFields` at lines 389–394 returns `{ ...reviewed, ...extractedFields }`. Overlapping extracted keys therefore replace reviewed values, including extracted `null` or empty strings. The form does not use `isReviewed` to change this merge.
- `onSubmit` at lines 189–240 constructs a payload from the form and calls the review API. On a non-null success response it navigates to history rather than applying the returned reviewed data. A later review-page initialization fetches the result and repeats the faulty merge. If stale original values are saved again, they can overwrite the correction.
- [Backend review persistence](../../../app/repositories/invoice_repository.py) `update_invoice_review` merges supplied fields into reviewed JSON, copies it to `reviewedData`, updates scalar fields and flushes; it does not overwrite the original extracted JSON. [Review service](../../../app/services/invoice_service.py) validates, records status/audit and commits. This is source evidence, not a live PostgreSQL verification. No backend persistence defect was reproduced.

The review schema permits omitted and explicit nullable fields. An omitted reviewed key should fall back to extraction. A stored reviewed zero is legitimate and must not be discarded. Explicit `null` or empty values can represent saved optional input and should not be casually treated as falsy missing data; the review API stores supplied keys. Separately, the [production feature adapter](../../../app/services/production_pair_feature_adapter.py) treats `null` and blank strings as unavailable for feature fallback while accepting zero. The display-versus-feature semantics for intentionally cleared optional fields need explicit preservation and regression coverage; the test failures below concern valid reviewed values incorrectly displaced by extracted null/empty values, not a claim that every explicit clear must become an extracted value.

## 3. Isolated mocked Angular test results

Narrow review tests were added to the existing [invoice review/payment spec](../../../../invoice-ai-frontend/src/app/invoice-review/components/invoice-payments/invoice-payments.component.spec.ts); no dedicated review-page spec existed. They render the actual review form in Angular TestBed with a mocked invoice API, route, router and toast service, and a stub payment child. There is no HTTP transport, backend startup or database connection.

Command, run in the frontend root:

```powershell
node .\node_modules\@angular\cli\bin\ng.js test --include 'src\app\invoice-review\components\invoice-payments\invoice-payments.component.spec.ts' --filter 'Invoice review initialization' --watch=false --progress=false
```

Final run: **4 failed, 3 passed, 21 unrelated tests skipped; exit code 1**. The first runner attempt skipped all tests because the new suite had inadvertently been placed inside a setup callback; the suite was moved to top level and rerun. No result from that initial attempt is counted.

| Case | Expected | Actual | Result |
|---|---|---|---|
| Reviewed vendor and invoice date | `NovaTech Consulting`; `2026-11-12` | `NovaTech Consulting Bill To: Example Research Buyer`; `2026-12-11` | FAIL; both assertions failed |
| Unreviewed result with empty reviewed object | Extracted vendor/date | Extracted vendor/date | PASS |
| Omitted reviewed vendor/date | Extracted vendor/date; reviewed-only `paymentTerms` retained | As expected | PASS |
| Reviewed `taxAmount: 0`, extracted 150 | `0` | `150` | FAIL |
| Reviewed `paymentTerms: Net 30`, extracted null | `Net 30` | empty input | FAIL |
| Reviewed `paymentTerms: Net 30`, extracted empty string | `Net 30` | empty input | FAIL |
| Manual correction with vendor/date confidence 0.95 | Submit corrected values through mocked API and navigate to history | Corrected payload sent; history navigation requested | PASS |

The four failing regression cases are intentionally retained as evidence and will keep the targeted suite red until an authorized correction. This is a mocked initialization reproduction, not an actual saved-and-reloaded invoice. Confidence did not prevent manual entry in the isolated test; this does not prove a live save or persistence.

## 4. Minimal correction recommendation — not implemented

Correct `mergeFields` so saved reviewed values win over corresponding extracted values while omitted reviewed keys retain extracted fallback. Preserve valid values such as numeric zero and distinguish an omitted key from explicit null/empty clears; do not use a truthiness-based merge. Maintain existing parsing of object/string reviewed JSON and form formatting, and verify behavior when `isReviewed` is false against the actual response contract. Add or retain focused tests for reviewed vendor/date, unreviewed and omitted fields, zero, extracted null/empty versus valid reviewed values, explicit clears, and save/reload; test the actual API response path with mocks as well as a separately authorized live workflow.

No backend source change is shown necessary for the reproduced merge defect. Backend persistence and the downstream adapter still require the planned runtime checks; an explicit-clear policy may require a separate decision if display and downstream fallback must agree.

## 5. Synthetic invoice integrity and expected data

The existing authorized [SRC-02 PDF](../../samples/digital_pdf/02_NovaTech_Consulting.pdf) was read without upload. Actual SHA-256 `487516b79376132bbea226bc63427964ca71da0d19cdf73cf6b309b07502ab50` matches both the [independent ground truth](../../ground_truth/ocr_v02a_source_ground_truth.json) and [v3 manifest](../ocr_validation_v3/benchmark_manifest.json). Actual page count **2** matches both records.

| Field | Independent expected value |
|---|---|
| invoiceNumber | SYN-2026-0002 |
| vendorName | NovaTech Consulting |
| invoiceDate | 2026-11-12 |
| dueDate | 2026-12-12 |
| subtotal / taxAmount / totalAmount | 1500.00 / 150.00 / 1650.00 |
| currency | USD |

The saved B03 benchmark result showed vendor continuation and invoice-date reversal, both at heuristic confidence 0.95. Actual future extraction may differ and must be captured rather than assumed. The independent truth and source PDF were not modified.

## 6. Controlled future live workflow

The original [E2E-01 plan](E2E-01_TEST_PLAN.md) specifies two copies of SRC-02, A and B. Use a unique run tag and record assigned IDs without changing the source PDF or invoice number. Following separately granted permissions:

1. Authenticate and capture a scoped baseline for history/dashboard and relevant records. Upload the same verified PDF twice via `POST /api/invoices/upload`; record the two generated invoice IDs and filenames.
2. Process each via `POST /api/invoices/{id}/process`; capture actual statuses and errors. Get `GET /api/invoices/{id}/result`; record raw text, all fields and heuristic confidence without assuming benchmark errors recur.
3. Correct the vendor, invoice date and other fields to the table above in `/review/{id}`. Verify UI validation and submit `PUT /api/invoices/{id}/review`; capture returned reviewed data and authenticated reviewer.
4. Reload `/review/{id}`, compare display with `GET /api/invoices/{id}/result` reviewed JSON and, if separately authorized, scoped read-only persisted scalar/audit evidence. Stop if stale values appear; do not submit a stale form. Compare history and dashboard before/after rather than assuming an empty database.
5. Test blank required fields, due-before-invoice and mismatched totals using invalid requests only with authorization and unchanged-state verification. Test invalid file selection locally without upload and, if approved, a missing-ID error. Do not induce a real processing failure without separate explicit write approval; failure handling can persist status/audits.

Review after processing can change status and payment summaries. Reprocessing an already reviewed invoice can reset reviewed fields; do not do so as part of this test. Audit verification may require separately approved scoped read-only database access because an audit listing endpoint was not identified. Do not capture credentials, tokens or unrelated records.

## 7. Exact future approval request

Approval must explicitly name the target environment/database, authorized operator, execution window and scope:

- **File / volume:** permit exactly two uploads of `benchmarks\\samples\\digital_pdf\\02_NovaTech_Consulting.pdf`, SHA-256 above, producing at most two new invoice records and two uniquely named uploaded PDF copies. No source modification.
- **Processing:** permit one processing attempt per newly created invoice, including up to two extraction records, raw text, confidence JSON and fields; `PROCESS` and relevant status-transition audit entries; invoice statuses/timestamps. A real failure may write a FAILED status/audit; no deliberate failure or reprocessing is included.
- **Review:** permit one intended review save per new invoice, with the eight values in section 5, plus reviewed JSON/scalars, reviewer/timestamps, status, derived invoice payment summary and `REVIEW`/status audits. Actual audit row counts depend on status transitions; do not assume an exact count. Extra save/retry requires separate approval.
- **Read-only verification:** separately authorize any database read needed to inspect only those new invoices and their audit records, plus the minimum baseline necessary to confirm preserved records. No SQL or browser actions are performed by this readiness task.
- **Backup and recovery:** the owner must verify a current usable backup and recovery plan for the approved database **and uploaded-file storage**, and identify the target and retention policy before execution. No backup restore, new database, deletion, cleanup or unrelated record change is authorized by this request. A failed upload can leave an orphaned stored file after a database failure; preserve and report it, do not clean it up without separate permission.
- **Protected scope:** no payment creation, payment voiding or modification of payment ID 12; no OCR/parser/model/configuration change. No E2E-03 or later scenario is authorized.

The correction to Angular production code, even if needed before live acceptance, also requires separate explicit approval.

## 8. Inventory and compliance

- Modified only the existing narrowly scoped [test spec](../../../../invoice-ai-frontend/src/app/invoice-review/components/invoice-payments/invoice-payments.component.spec.ts), adding mocked review initialization cases.
- Created only this readiness report. E2E-01 plan/register, source PDFs, ground truth, prior evidence and production application code were not changed.
- No live API, database access, application startup, upload, payment operation, installation, migration, deletion, cleanup or model/OCR modification. Angular's isolated test build and jsdom runner were used with mocked dependencies.
