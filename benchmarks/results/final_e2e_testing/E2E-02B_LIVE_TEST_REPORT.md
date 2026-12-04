# E2E-02B Live Invoice Workflow Report

**Verdict: PARTIALLY COMPLETED.** Run identifier: `E2E-20261205-3f676c4b`. The first authorized invoice upload succeeded, but its success screen displayed an incorrect size. In accordance with the stop-on-defect instruction, the upload scenario was stopped before the second upload. The independent safe error-handling scenario also exposed a defect and was stopped. Dependent processing and review scenarios were not executed.

## Environment and prerequisites

- Existing Angular frontend: `http://localhost:4200`; existing FastAPI backend: `http://localhost:8000`. Neither was started or restarted for this run.
- Existing PostgreSQL 18.4: `localhost:5432`, database `invoice_ai_db`, schema `public`; read-only inspection was used. Current Alembic revision and repository head were both `e21b7a9c403d`.
- Backend virtual environment was used for local read-only checks. Tesseract `5.5.3.20260724` and English language data were present.
- Backend startup calls `Base.metadata.create_all`; avoiding a restart prevented that startup path from running during this task.
- Configured invoice storage: `D:\Invoice Data Extraction\angular-python\invoice-ai-backend-fastapi\uploads\invoices`.
- The existing Angular sign-in page authenticated the approved user after the backups. The session subject was checked against the approved user without recording credentials or a token.
- **Sensitive-data incident:** Re-reading the supplied request attachment returned its credentials in session tool output. No credentials or token were intentionally placed in this report, the scenario CSV or screenshots. Treat the affected credential as exposed and arrange rotation through the owner's approved process; no password change was performed here.
- Reviewed [E2E-01 plan](E2E-01_TEST_PLAN.md), [scenario register](e2e_test_scenarios.csv), [E2E-02 readiness](E2E-02_READINESS_REPORT.md), [E2E-02A correction](E2E-02A_CORRECTION_REPORT.md), and [OCR-V04 acceptance](../ocr_research_analysis/OCR-V04_FINAL_ACCEPTANCE_REPORT.md). No earlier evidence was overwritten.

## Backup and baseline

Before authentication or invoice writes, backups were created under the access-restricted directory:

`C:\Users\Ushahprabha\.copilot\session-state\01302708-3b90-44a8-ac93-e6604256e4c5\files\e2e02b-backup-20261205-001751-3f676c4b`

| Backup | Verification |
|---|---|
| `invoice_ai_db.dump` | `pg_dump` exited 0; `pg_restore --list` exited 0 and listed 70 entries. Size 53,451 bytes; SHA-256 `6f098807de4ada4754be3323d5ba73380c699bc00b967575152481b5d9bc1d50`. Archive readability does **not** prove successful restoration. |
| `invoice_upload_storage.zip` | 28 source files, 1,073,034 source bytes. Relative paths, sizes and SHA-256 hashes were checked against the archive and source; SHA-256 `2d6a1e02693a666b2e26519502084c76a788314e11ba174642a431802b52ad28`. |

A protected per-file inventory and `baseline_fingerprints.json` were saved alongside the backups. Baseline counts were users 2, invoices 30, extracted invoice data 27, payments 5, payment allocations 5, audit logs 163 and invoice line items 0. Payment 12 existed and was voided. Existing row fingerprints, storage inventory and normalized schema-only fingerprint were captured; a post-sign-in read-only comparison showed no baseline row changes.

## Authorized source and actual upload

Only [SRC-02](../../samples/digital_pdf/02_NovaTech_Consulting.pdf) was uploaded. SHA-256 `487516b79376132bbea226bc63427964ca71da0d19cdf73cf6b309b07502ab50` and two pages matched both [independent ground truth](../../ground_truth/ocr_v02a_source_ground_truth.json) and the [v3 manifest](../ocr_validation_v3/benchmark_manifest.json). The independent values are invoice number `SYN-2026-0002`, vendor `NovaTech Consulting`, invoice date `2026-11-12`, due date `2026-12-12`, subtotal 1500.00, tax 150.00, total 1650.00 and currency USD.

| Instance | Result |
|---|---|
| A | Angular `POST /api/invoices/upload` returned HTTP 200 and success; generated invoice ID **83**, initial upload status `uploaded`, processing status `Uploaded`. The database record and stored file were confirmed read-only. Stored file `uploads/invoices/c719179c-0bbf-4d17-86a3-128fd175a705.pdf` is 3,311 bytes and has the source SHA-256 above. CREATE audit ID 315 relates to invoice 83. |
| B | Not uploaded: scenario stopped following the confirmed first-upload display defect. Duplicate-file protection was not tested. |

### Confirmed upload display defect

The success screen reported `0 bytes` and a blank MIME type for invoice 83 ([screenshot](E2E-02B_screenshots/invoice-A-upload.png)), despite the stored PDF being 3,311 bytes. The backend [upload response](../../../app/routers/invoice_router.py) returns neither size nor MIME type. Angular's [`normalizeUpload`](../../../../invoice-ai-frontend/src/app/services/invoice-api.service.ts) uses `pickNum`'s zero default and an empty string for those absent values; [`upload`](../../../../invoice-ai-frontend/src/app/invoice-upload/components/invoice-upload-page/invoice-upload-page.component.ts) renders them as actual metadata. The upload itself and file hash were successful; this is a display/contract mismatch, not evidence that the file is empty. No correction was made.

## Extraction, review, history and dashboard

No invoice was processed, so no live extraction values, raw text, OCR confidence or field-versus-truth comparisons exist for this run. No review was saved or reloaded, and no reviewer or reviewed-field persistence was verified. The E2E-02A mocked regression results remain prior evidence, not proof of this live integration. History search, dashboard post-review counts, navigation and review form validation were not executed because their scenario prerequisites were not met. The initial dashboard, before the upload, displayed total 30, uploaded 3, processing 0, processed 23, reviewed 2 and failed 0; these are not post-review verification.

## Safe validation and error handling

- Selecting the existing ground-truth JSON as an unsupported local file showed `Only PDF, PNG, or JPEG files are allowed.`, left Upload disabled, and generated zero upload POSTs ([screenshot](E2E-02B_screenshots/unsupported-file-validation.png)). The file was not uploaded.
- A read-only query first confirmed invoice ID `2147483647` did not exist. Navigating to its review page issued a GET for its result; the browser reported a CORS-blocked request and displayed `Cannot reach the server. Check that the API is running.` rather than a not-found message ([screenshot](E2E-02B_screenshots/missing-invoice-result.png)). The browser could not expose the HTTP response status. No processing request was sent.
- The missing-invoice branch in [`get_invoice_result_services`](../../../app/services/invoice_service.py) references `status.HTTP_404_BAD_REQUEST`, which is not defined in the installed FastAPI status module; a local check confirmed `HTTP_404_NOT_FOUND` is defined. The missing constant causes an exception before the intended `HTTPException` can be constructed. This source/runtime fact explains the error path; the browser's CORS failure prevented direct observation of the server response status. The affected scenario was stopped and no code was changed.
- Required review-field, date and financial validation was not executed: there is no processed test invoice. No claims are made about these validations.

## Scenario outcomes

Detailed steps, evidence and outcomes are recorded in [E2E-02B_SCENARIO_RESULTS.csv](E2E-02B_SCENARIO_RESULTS.csv). The original scenario register remains unchanged.

| ID | Status | Summary |
|---|---|---|
| E2E-02-01 | FAIL | First upload succeeded but its UI falsely reported zero bytes; stopped before B, so the two-upload acceptance condition is also incomplete. |
| E2E-02-02 | BLOCKED | Both uploads were not completed; processing and extraction not run. |
| E2E-02-03 | BLOCKED | Processing prerequisite not met; no review saved. |
| E2E-02-04 | BLOCKED | No reviewed invoice to reload. |
| E2E-02-05 | BLOCKED | Reviewed-invoice prerequisite not met; post-review history/dashboard not tested. |
| E2E-02-06 | BLOCKED | No processed invoice for unsaved review validation. |
| E2E-02-07 | FAIL | Unsupported-file validation passed; missing-result UI gave a misleading server-unreachable error and the source references a nonexistent status constant. |

## Final reconciliation

All comparisons were read-only and compared each pre-existing row fingerprint to baseline.

| Table | Baseline | Final | Delta | Existing rows changed/missing |
|---|---:|---:|---:|---:|
| users | 2 | 2 | 0 | 0 |
| invoices | 30 | 31 | +1 | 0 |
| extracted_invoice_data | 27 | 27 | 0 | 0 |
| payments | 5 | 5 | 0 | 0 |
| payment_allocations | 5 | 5 | 0 | 0 |
| audit_logs | 163 | 164 | +1 | 0 |
| invoice_line_items | 0 | 0 | 0 | 0 |

The only new invoice is 83 and the only new audit is invoice 83's CREATE audit, ID 315. No extraction or review record was created. Payment 12's fingerprint remained identical to its voided baseline; no payment or allocation was created. Upload storage changed from 28 to 29 files: the one new file is invoice 83's verified copy, and all 28 existing files retained their original sizes and hashes. The normalized schema-only SHA-256 was unchanged: `ff7d960c7eaf9b2bede257cd2525e3b3974cdc9d22b2601faf88c822277ec472`. No unauthorized database or storage change was detected. Invoice 83 and its file remain in place; no cleanup or restoration was attempted.

## Evidence and follow-up

New evidence consists of this report, [scenario results](E2E-02B_SCENARIO_RESULTS.csv), and screenshots [upload ready](E2E-02B_screenshots/upload-ready.png), [invoice A upload](E2E-02B_screenshots/invoice-A-upload.png), [unsupported-file validation](E2E-02B_screenshots/unsupported-file-validation.png), and [missing-invoice result](E2E-02B_screenshots/missing-invoice-result.png). The protected backups and inventories are separate from the research evidence. No application source or existing research evidence was modified.

Resolve or obtain an explicit decision on the two defects before resuming the affected scenarios; any code change requires separate approval. A continuation must explicitly account for retained invoice 83, any remaining upload authorization, and the unexecuted processing, review, reload, history, dashboard and validation checks. Corrected vendor/date use in ML features belongs to E2E-04 and was not tested. Except for the credential exposure in session tool output noted above, the restrictions were observed: no payments, predictions, database writes outside authorized application upload/audit, schema changes, package installations, application startups, OCR/parser/model changes, deletion or cleanup were performed.
