# OCR-V02A-FIX Validation Report

## Verdict: PASS WITH DOCUMENTED LIMITATIONS

## Configuration and runtime

- Root cause: local `.env` set `TESSERACT_CMD` to `C:\Program Files\TessSSeract-OCR\tesseract.exe`.
- Corrected only that setting to `C:\Program Files\Tesseract-OCR\tesseract.exe`.
- Existing application OCR utility resolved that executable and returned Tesseract 5.5.3.20260724; configured language `eng` was available among ['eng', 'osd'].
- This is an environment correction, not an OCR algorithm or parser improvement.

## Integrity and coverage

All 10/10 authorized source hashes and page counts match independent ground truth. All 10/10 benchmark-document hashes match the v2 manifest; derived samples and both ground-truth files were not regenerated or modified. Derived ground-truth SHA-256: `b1544ab24493a7713731d7509b3bae2b444b071cf288426c93953deb6bb56e25`. All v2 evidence hashes were verified unchanged after extraction.

| Source | Filename | Pages | SHA-256 |
|---|---|---:|---|
| SRC-01 | 01_Acme_Office_Supplies.pdf | 1 | `c82cc80621a544f3d6c459b9c5a798bca87f54a9676072be06af509c454eef93` |
| SRC-02 | 02_NovaTech_Consulting.pdf | 2 | `487516b79376132bbea226bc63427964ca71da0d19cdf73cf6b309b07502ab50` |
| SRC-03 | 03_Blue_Cedar_Logistics.pdf | 1 | `2609d0891fb4dc02bcf8a5a3cc64918226ca04f7b993cefe7a611bf988dc859f` |
| SRC-04 | 04_Orchid_Print_Studio.pdf | 1 | `63242b3f39af2b92e9e9b0300e2aeb6e50e974a3a4b10c5a062599481c9e3bda` |
| SRC-05 | 05_Silverline_Equipment.pdf | 1 | `fba660393501d7a68bc3fed5763029e11edbdfa4f84a8a95e6a9fc5af5f7e9d8` |
| SRC-06 | 06_Maple_Cloud_Services.pdf | 2 | `81cda58b69dbce6b5a034adcad7599668ff6783a051bd2554bc09d52429fdd93` |
| SRC-07 | 07_Harbor_Facility_Care.pdf | 1 | `04d08aa4f17f7313fd1e030ed6d2de244d2200c5c8952ad41a0de8363d17380c` |
| SRC-08 | 08_Cobalt_Industrial_Tools.pdf | 1 | `a95d84be21948cfe592f3353cf0c43a1c0001feeeb88a1158a654a31195aa772` |
| SRC-09 | 09_Juniper_Design_Works.pdf | 1 | `b44620fa6c95c444b557319a1a9a32fcde4804fa8b6b30ca44be0daa4479c485` |
| SRC-10 | 10_Atlas_Training_Solutions.pdf | 2 | `b1da4c78c2b5398cbf8c7c4158f3cac321e800a9910bd2bbc97c2c194b524445` |

The same ten documents and original transformations were reused: two single-page and one multi-page digital PDF, two single-page and one multi-page scanned PDF, one mixed PDF, a JPG, a PNG, and a noisy PNG. Expected values and status were verified against the independent source JSON before extraction; no fuzzy matching was used. Normalization and denominators are identical to v2.

## Before and after metrics

| Metric | Initial v2 | Corrected v3 |
|---|---|---|
| Execution success | 3/10 (30.00%) | 10/10 (100.00%) |
| Non-null availability | 29/80 (36.25%) | 80/80 (100.00%) |
| Expected-present availability | 29/80 (36.25%) | 80/80 (100.00%) |
| Expected-present accuracy | 23/80 (28.75%) | 68/80 (85.00%) |
| Core-field accuracy | 10/40 (25.00%) | 31/40 (77.50%) |
| Correctly absent fields | 0/0 (N/A) | 0/0 (N/A) |
| All core fields correct | 1/10 (10.00%) | 4/10 (40.00%) |

| Per-field accuracy | Initial v2 | Corrected v3 |
|---|---|---|
| invoiceNumber | 4/10 (40.00%) | 10/10 (100.00%) |
| vendorName | 1/10 (10.00%) | 4/10 (40.00%) |
| invoiceDate | 2/10 (20.00%) | 7/10 (70.00%) |
| dueDate | 3/10 (30.00%) | 7/10 (70.00%) |
| subtotal | 3/10 (30.00%) | 10/10 (100.00%) |
| taxAmount | 3/10 (30.00%) | 10/10 (100.00%) |
| totalAmount | 3/10 (30.00%) | 10/10 (100.00%) |
| currency | 4/10 (40.00%) | 10/10 (100.00%) |

| Field classification | Initial v2 | Corrected v3 |
|---|---:|---:|
| Missing expected | 51 | 0 |
| Incorrect extracted | 6 | 12 |
| Unexpected extracted | 0 | 0 |
| Unknown ground truth | 0 | 0 |

## Per-document extraction results

Raw text, heuristic confidences and timings are recorded in `extraction_results.csv`; independent field comparisons are in `field_comparison.csv`.

| ID | Type | Source | Pages expected/actual | Actual modes | Execution | Extracted values and confidence | Error |
|---|---|---|---|---|---|---|---|
| B01 | single_page_digital_pdf | SRC-01 | 1/1 | 1:embedded_text | success | invoiceNumber='SYN-2026-0001' (confidence=0.95); vendorName='Acme Office Supplies INVOICE' (confidence=0.95); invoiceDate='2026-11-11' (confidence=0.95); dueDate='2026-11-12' (confidence=0.95); subtotal=750.0 (confidence=0.93); taxAmount=75.0 (confidence=0.98); totalAmount=825.0 (confidence=0.73); currency='INR' (confidence=0.9) |  |
| B02 | single_page_digital_pdf | SRC-03 | 1/1 | 1:embedded_text | success | invoiceNumber='SYN-2026-0003' (confidence=0.95); vendorName='Blue Cedar Logistics' (confidence=0.95); invoiceDate='2026-11-13' (confidence=0.95); dueDate='2026-12-13' (confidence=0.95); subtotal=2500.0 (confidence=0.93); taxAmount=250.0 (confidence=0.98); totalAmount=2750.0 (confidence=0.73); currency='EUR' (confidence=0.9) |  |
| B03 | multi_page_digital_pdf | SRC-02 | 2/2 | 1:embedded_text, 2:embedded_text | success | invoiceNumber='SYN-2026-0002' (confidence=0.95); vendorName='NovaTech Consulting Bill To: Example Research Buyer Test Accounts Payable Department' (confidence=0.95); invoiceDate='2026-12-11' (confidence=0.95); dueDate='2026-12-12' (confidence=0.95); subtotal=1500.0 (confidence=0.93); taxAmount=150.0 (confidence=0.98); totalAmount=1650.0 (confidence=0.73); currency='USD' (confidence=0.9) |  |
| B04 | single_page_scanned_pdf | SRC-01 | 1/1 | 1:ocr | success | invoiceNumber='SYN-2026-0001' (confidence=0.95); vendorName='Acme Office Supplies INVOICE' (confidence=0.95); invoiceDate='2026-11-11' (confidence=0.95); dueDate='2026-11-12' (confidence=0.95); subtotal=750.0 (confidence=0.93); taxAmount=75.0 (confidence=0.98); totalAmount=825.0 (confidence=0.73); currency='INR' (confidence=0.9) |  |
| B05 | single_page_scanned_pdf | SRC-03 | 1/1 | 1:ocr | success | invoiceNumber='SYN-2026-0003' (confidence=0.95); vendorName='Blue Cedar Logistics' (confidence=0.95); invoiceDate='2026-11-13' (confidence=0.95); dueDate='2026-12-13' (confidence=0.95); subtotal=2500.0 (confidence=0.93); taxAmount=250.0 (confidence=0.98); totalAmount=2750.0 (confidence=0.73); currency='EUR' (confidence=0.9) |  |
| B06 | multi_page_scanned_pdf | SRC-02 | 2/2 | 1:ocr, 2:ocr | success | invoiceNumber='SYN-2026-0002' (confidence=0.95); vendorName='NovaTech Consulting Bill To: Example Research Buyer Test Accounts Payable Department' (confidence=0.95); invoiceDate='2026-12-11' (confidence=0.95); dueDate='2026-12-12' (confidence=0.95); subtotal=1500.0 (confidence=0.93); taxAmount=150.0 (confidence=0.98); totalAmount=1650.0 (confidence=0.73); currency='USD' (confidence=0.9) |  |
| B07 | mixed_pdf | SRC-02 | 2/2 | 1:embedded_text, 2:ocr | success | invoiceNumber='SYN-2026-0002' (confidence=0.95); vendorName='NovaTech Consulting Bill To: Example Research Buyer Test Accounts Payable Department' (confidence=0.95); invoiceDate='2026-12-11' (confidence=0.95); dueDate='2026-12-12' (confidence=0.95); subtotal=1500.0 (confidence=0.93); taxAmount=150.0 (confidence=0.98); totalAmount=1650.0 (confidence=0.73); currency='USD' (confidence=0.9) |  |
| B08 | jpg_invoice | SRC-01 | 1/1 | 1:ocr | success | invoiceNumber='SYN-2026-0001' (confidence=0.95); vendorName='Acme Office Supplies INVOICE' (confidence=0.95); invoiceDate='2026-11-11' (confidence=0.95); dueDate='2026-11-12' (confidence=0.95); subtotal=750.0 (confidence=0.93); taxAmount=75.0 (confidence=0.98); totalAmount=825.0 (confidence=0.73); currency='INR' (confidence=0.9) |  |
| B09 | png_invoice | SRC-03 | 1/1 | 1:ocr | success | invoiceNumber='SYN-2026-0003' (confidence=0.95); vendorName='Blue Cedar Logistics' (confidence=0.95); invoiceDate='2026-11-13' (confidence=0.95); dueDate='2026-12-13' (confidence=0.95); subtotal=2500.0 (confidence=0.93); taxAmount=250.0 (confidence=0.98); totalAmount=2750.0 (confidence=0.73); currency='EUR' (confidence=0.9) |  |
| B10 | noisy_image | SRC-03 | 1/1 | 1:ocr | success | invoiceNumber='SYN-2026-0003' (confidence=0.95); vendorName='Blue Cedar Logistics' (confidence=0.95); invoiceDate='2026-11-13' (confidence=0.95); dueDate='2026-12-13' (confidence=0.95); subtotal=2500.0 (confidence=0.93); taxAmount=250.0 (confidence=0.98); totalAmount=2750.0 (confidence=0.73); currency='EUR' (confidence=0.9) |  |

## Before/after mean timings

Wall-clock milliseconds, initial v2 / corrected v3. PDF includes both digital and OCR documents; failed initial OCR and skipped parser calls make timings non-comparable as algorithm performance measurements.

| Type | N | Reader ms | Parser ms | Total offline ms |
|---|---:|---:|---:|---:|
| jpg | 1 | 6721.51 / 8199.99 | 0.00 / 2.59 | 6724.06 / 8203.62 |
| pdf | 7 | 9476.02 / 9362.91 | 9.75 / 6.71 | 9487.60 / 9371.20 |
| png | 2 | 7792.70 / 7715.68 | 0.00 / 1.77 | 7804.40 / 7725.17 |

## Remaining failures and limitations

- None.

Field inaccuracies are shown separately in `field_comparison.csv`; execution success does not imply field accuracy. A small synthetic sample cannot establish production accuracy, and heuristic confidence is not calibrated.

## Evidence and compliance

Results: `benchmark_manifest.json`, `extraction_results.csv`, `field_comparison.csv`, `validation_summary.json`, `processing_timings.csv`, and `OCR-V02A_FIX_VALIDATION_REPORT.md`, all under `benchmarks/results/ocr_validation_v3/`. The v2 evidence remains unchanged. The only modified pre-existing files were the local `.env` TESSERACT_CMD and the benchmark script's v3 rerun support. No application source, configuration defaults, parser/OCR algorithms, ground truth, sample PDFs/images, packages, Angular, or models changed. No application startup, database access, live API calls, or access to `uploads/invoices/` occurred.
