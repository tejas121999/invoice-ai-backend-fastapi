# E2E-01 Final Integration Test Plan

Thesis: **Machine Learning Approaches for Detecting Duplicate Payments in Accounts Payable Systems**

Status: planning complete; all scenarios **NOT EXECUTED**. This plan is not authorization to run them. The scenario register is [e2e_test_scenarios.csv](e2e_test_scenarios.csv).

## 1. Scope and readiness

Exercise the existing invoice, payment and prediction workflows in E2E-02 to E2E-04, followed by E2E-05 regression and acceptance. No bank transaction, gateway, transaction lifecycle, new feature, model training or OCR tuning is part of this plan. Authentication is required. Existing records, especially previously voided payment ID 12, must be preserved; its current state has not been checked here.

**Source-confirmed review reload defect / acceptance risk:** [review component](../../../../invoice-ai-frontend/src/app/invoice-review/components/invoice-review-page/invoice-review-page.component.ts) `mergeFields` returns `{ ...reviewed, ...extractedFields }`, so extracted values win on overlapping keys. The [repository](../../../app/repositories/invoice_repository.py) retains `extractedFieldsJson` when saving review, and the [result endpoint](../../../app/routers/invoice_router.py) returns both objects. Thus, where the returned original and reviewed values differ, the current form construction selects the original on reload, and saving that form again can overwrite the correction. This is a confirmed code-path defect and a potential blocker to the required review/reload acceptance; no live runtime outcome has been claimed. E2E-02 must verify the UI and saved values separately. Stop before re-saving stale values; report the discrepancy rather than accepting an API-only success. Any correction requires separate authorization and is outside E2E-01.

Reprocessing an invoice resets reviewed fields in `save_extract_result`; never reprocess a reviewed test invoice without separate approval and a documented reason. The UI offers payment void to authenticated users; the inspected router checks authentication, not a role. An authorized operator is an operational prerequisite, not a claim of role-based enforcement.

## 2. Source-backed workflow

Frontend routes in [app.routes.ts](../../../../invoice-ai-frontend/src/app/app.routes.ts): `/login`; authenticated `/dashboard`, `/upload`, `/review/:id`, `/history`. Payments, payment details, void and pair prediction are sections of `/review/:id`, not standalone routes. Dashboard includes an on-demand duplicate-risk check. Empty and unknown paths redirect to `/dashboard`.

| Workflow | Actual endpoint | Dependency / observable behavior |
|---|---|---|
| Sign in | `POST /api/auth/login` | Bearer authentication for invoice, payment and prediction routes. |
| Upload | `POST /api/invoices/upload` | Multipart `file` and `uploadedBy`; backend uses authenticated user. Creates invoice, audit and uploaded file. |
| Process | `POST /api/invoices/{invoice_id}/process` | History action; reader/OCR/parser then extraction, status and audit persistence. |
| Results and review | `GET /api/invoices/{invoice_id}/result`; `PUT /api/invoices/{invoice_id}/review` | Result includes raw text, fields, confidence and reviewed JSON. Processing precedes review. Review validates dates and subtotal + tax = total. |
| History and status dashboard | `GET /api/invoices/`; `GET /api/invoices/{invoice_id}`; `GET /api/invoices/metrics/summary` | Lists, details, status counts and derived payment summary. |
| Invoice features | `GET /api/invoices/{invoice_id}/features` | Separate invoice feature endpoint; not the production 13-feature allocation-pair prediction. |
| Payments | `POST` / `GET /api/invoices/{invoice_id}/payments`; `GET /api/payments/{payment_id}`; `POST /api/payments/{payment_id}/void` | Reviewed positive total and currency required for recording. Capture allocation ID on create; it differs from payment ID. Void retains history. |
| Prediction | `POST /api/predictions/duplicate-payment` | Takes two distinct eligible allocation IDs and returns features plus both model outputs. |
| Duplicate dashboard | `POST /api/predictions/duplicate-payment/check` | On-demand organizational check, no request body; PostgreSQL read-only repeatable-read snapshot. Returns only pairs classified Duplicate by either model. |

Primary references: [invoice router](../../../app/routers/invoice_router.py), [invoice service](../../../app/services/invoice_service.py), [payment router](../../../app/routers/payment_router.py), [payment service](../../../app/services/payment_service.py), [prediction router](../../../app/routers/prediction_router.py), [dashboard API documentation](../../../docs/duplicate_risk_dashboard_api.md), [payment API documentation](../../../docs/payment_creation_api.md), and [payment UI](../../../../invoice-ai-frontend/src/app/invoice-review/components/invoice-payments/invoice-payments.component.html).

## 3. Prior evidence, not new execution

- [OCR-V04](../ocr_research_analysis/OCR-V04_FINAL_ACCEPTANCE_REPORT.md): v3 executed 10/10; 68/80 fields correct; 12 errors (six vendor, three invoice date, three due date). Review-to-feature runtime remains unverified. OCR confidence is heuristic, not calibrated; accurate human correction is the goal, not perfect OCR.
- [MLE-06A](../mle06_research_evidence/MLE-06A_COMPLETION_REPORT.md): synthetic research test results and figures reconciled; on 26 test pairs, LR detected 0/5 duplicates and RF 2/5. Experimental v2 models are separate from the application artifacts. Do not equate these findings to live model performance or guarantee prediction labels.
- [Payment API evidence](../../../docs/payment_creation_api.md) documents create, warning, void, summary and eligibility behavior; [payment service tests](../../../tests/test_payment_service.py) and [payment component tests](../../../../invoice-ai-frontend/src/app/invoice-review/components/invoice-payments/invoice-payments.component.spec.ts) contain focused cases. Their existence is not evidence that they passed in this task.
- [Dashboard API documentation](../../../docs/duplicate_risk_dashboard_api.md), [dashboard backend tests](../../../tests/test_duplicate_risk_dashboard.py) and [dashboard UI tests](../../../../invoice-ai-frontend/src/app/dashboard/components/dashboard-page/dashboard-page.component.spec.ts) describe on-demand behavior, exclusions and error paths. Some tests use SQLite and mocked predictions; they do not prove a PostgreSQL/browser integration run. No separate payment or dashboard acceptance report was located in the inspected project documentation; the user reports those workstreams accepted.

## 4. Controlled synthetic data and safety gate

**Before any future execution:** obtain explicit approval for each persistent-write scenario, approved target environment, authorized operator, window and maximum records. Confirm database target and backup/recovery arrangements with its owner; do not create or restore a database, delete records or clean up. Verify selected files against their manifest hashes, authenticate, record baseline relevant statuses and known ID 12, and capture only minimal synthetic evidence. The target's actual current state, credentials, permissions, model availability and duplicate-check capacity are unknown until separately authorized readiness checks. Never expose tokens, credentials or other people's invoice data in evidence.

Use the authorized [SRC-02 PDF](../../samples/digital_pdf/02_NovaTech_Consulting.pdf) twice, only after approval. Hash SHA-256 `487516b79376132bbea226bc63427964ca71da0d19cdf73cf6b309b07502ab50`. Independent [ground truth](../../ground_truth/ocr_v02a_source_ground_truth.json): invoice `SYN-2026-0002`, vendor `NovaTech Consulting`, invoice date `2026-11-12`, due `2026-12-12`, subtotal 1500.00, tax 150.00, total 1650.00 USD. Accepted B03 saved evidence showed vendor continuation and invoice-date reversal; a new extraction may differ. Correct to ground truth regardless of confidence. The PDF and invoice number are intentionally the same in both records; distinguish test instances **A** and **B** using assigned invoice IDs and a unique run tag `E2E-YYYYMMDD-<operator-chosen-unique-suffix>`. Do not change the PDF or invent a different invoice number. Capture source hash, run tag, generated invoice/payment/allocation IDs; backend assigns IDs and upload filenames.

These are simulated accounting records only: an authorized test operator must attest that the external-payment confirmation is a **test simulation**, never a real transfer. No bank interaction is performed. Choose a valid non-future actual test date, use USD and unique idempotency keys generated by the UI. References and values:

| Instance | Action after approved review | Expected active paid / remaining / overpaid / status |
|---|---|---|
| A | P1: 800.00 USD, reference `<tag>-MATCH` | 800 / 850 / 0, partially_paid |
| A | P2: 850.00 USD, same reference `<tag>-MATCH`, distinct key | 1650 / 0 / 0, paid; exact-reference warning is non-blocking |
| B | P3: 1650.00 USD, reference `<tag>-FULL` | 1650 / 0 / 0, paid |
| A | P4: 10.00 USD, reference `<tag>-OVER`; first cancel 409, then separately approved confirm | Before confirmation unchanged; after confirmation 1660 / 0 / 10, overpaid |
| A | Void only P4 with reason `E2E synthetic overpayment reversal <tag>` | 1650 / 0 / 0, paid; P4 and allocation remain, excluded from active features |

Two independently recorded partial payments are legitimate in this simulation; deliberately matching references tests a warning, not proof of duplication. Future runs should use distinct reference tags so existing records cannot collide. P1/P2 and P3 have distinct allocation IDs. Before void, P1/P2 on A and P1/P3 across A/B are eligible if all validation prerequisites hold. With both reviews at truth and no other active test payments, P1/P3 must have `vendorSimilarity=1.0`, `invoiceNumberSimilarity=1.0`, `dateDifferenceDays=0`, `exactAmountMatch=true`, `amountDifference=0`, `amountSimilarity=1.0`, `currencyMatch=true`; after P2, both invoice aggregate totals are 1650, so `paidAmountMatch=true`, `paidAmountSimilarity=1.0`, and `partialPaymentRatio=1.0`. References differ, so do not assert an arbitrary reference similarity. `samePaymentRun` may be null; preserve missing-input indicators. The approved [13-feature mapping](../../../docs/payment_prediction_feature_mapping.md) includes those eight plus `paymentTermsSimilarity`, `paymentReferenceSimilarity`, `samePaymentRun`, `paidAmountMatch`, `paidAmountSimilarity`, `partialPaymentRatio`; due date and payment date are not direct feature inputs. Do not assume prediction class.

Dashboard evaluation is organization-wide, not scoped to this tag. Pre-existing eligible data can alter counts and pairs or exceed configured limits. Compare captured pair IDs and per-pair results only under an unchanged snapshot; do not assume three payments globally or force other records ineligible. A dashboard failure or scan/pair cap must be recorded, not bypassed by editing or deleting records.

**Expected persistent effects:** upload creates two files, two invoice records and CREATE audits; processing adds/updates extraction, raw text, statuses and audit records; review updates reviewed JSON/scalars, status, payment summary and audit; each confirmed payment creates a payment, allocation, summary update and CREATE audit; P4 void updates that payment and summary, retaining allocation and adding VOID audit. Validation failures should not create business records, but a failed processing attempt may persist a failed status/audit: deliberately inducing processing failure requires separate write approval. Predictions/checks are designed not to persist predictions; verify rather than assume. Counts and audit details can include status-transition entries beyond these business actions.

Payment and audit verification may require a separately approved **read-only** database inspection by an authorized operator: no audit-list API was found in the inspected routers. Never rely on UI status alone as audit proof. Do not inspect unrelated data. As there is no allocation-list API in this UI, capture allocation IDs in each successful creation response before navigating away.

## 5. Scenario sequencing and evidence

The CSV defines detailed independent assertions, preconditions, exact actions, effects and priorities. Execute only after the appropriate authorization:

1. **E2E-02** upload A and B, process, inspect result and confidence, correct and save all truth fields, reload and compare UI with reviewed JSON/scalars; test validation and safe error handling. Stop before any stale reload is saved.
2. **E2E-03** only after reliable reviewed financials: record P1/P2/P3, verify warning/history/status, test P4 denial and approved confirmation, then authorized P4 void and audit. Preserve all prior records.
3. **E2E-04** use captured allocations, verify the approved feature contract and both model results, fallback where an already eligible record with unavailable reviewed vendor/date is explicitly approved and available; otherwise mark that case blocked. Compare dashboard pair results, exclusions and errors. A positive label is a potential risk, not a confirmed duplicate.
4. **E2E-05** review outputs, existing targeted regression/build results, approved future build/test checks, redacted screenshots and acceptance decisions. Do not rerun every module test by default.

Record scenario ID, timestamp, operator, target identifier, approvals, inputs, invoice/payment/allocation IDs, expected and actual response/status, redacted screenshots, relevant read-only audit evidence, and pass/fail/blocked. Capture UI and API results without access tokens, personal information or unrelated records. For each status or payment summary, compare before/after rather than assuming a clean shared database.

## 6. E2E-05 acceptance and build checks

- All critical scenarios pass or have an explicitly accepted limitation; persistence, reload display, data integrity, payment arithmetic/audit, feature use and error handling are not replaced by high OCR or ML scores. Treat the identified reload defect as an integration blocker if reproduced for required corrections.
- Compare screenshots for upload/result/review, history/status dashboard, payment warnings/history/void, both-model feature output and duplicate-risk dashboard; annotate synthetic test IDs and limitations. Screenshots are future evidence, not captured here.
- With separate approval for processes and generated build files, run the existing frontend `npm run build` in the frontend root and selected existing frontend/backend regression tests appropriate to changed integration boundaries. Verify results and record failures/skips. Do not install packages. Inspect tests and environment before running: importing [main.py](../../../app/main.py) calls `Base.metadata.create_all` against the configured database, and PostgreSQL concurrency tests use `PAYMENT_TEST_DATABASE_URL`. Never run a test that can connect to or alter the shared database without explicit authorization; choose reviewed isolated in-memory tests instead. A frontend build does not by itself prove runtime integration.
- Report OCR's three-source synthetic, simulated-scan, English-only, single-run and uncalibrated-confidence limitations; ML research is small and synthetic with uncalibrated probabilities and no proven real-world generalization. Distinguish those accepted research limitations from workflow failures. No perfect OCR or perfect model prediction threshold is required.

## 7. E2E-01 completion

Only this plan and the scenario CSV are newly created. No application, configuration, benchmark evidence or database changes; no uploads, application startup, API calls, browser writes, test execution, retraining, installation, cleanup or deletion occurred. **Verdict: PLAN COMPLETE WITH DOCUMENTED INTEGRATION RISK; execution not authorized or performed.**
