# OCR-V02A Controlled OCR Validation Report

## Final verdict: PARTIALLY COMPLETED

Benchmark execution was offline and used the existing document-reader helpers, image preprocessing, installed Tesseract OCR, and invoice parser. The reader's path guard restricts the public path resolver to `uploads/invoices/`; to comply with the explicit no-access restriction, the harness called its existing `read_pdf_text` / `read_image_text` helpers directly on authorized benchmark files. No application, database, or API was started.

## Archive and source verification

- Archive: `C:\Users\Ushahprabha\Downloads\OCR_V02A_Synthetic_Invoice_Benchmark.zip`
- Archive SHA-256: `d954f260a5674e2111c8b5e68cecd8a57e60267ff581c165a1f6ce7687babe88`
- ZIP inventory: 10 authorized PDFs, README present, and archived ground truth identical to the local independent JSON.
- Extraction: 11 new files extracted; the identical ground-truth copy was skipped; conflicts: 0.
- Source verification: 10/10 PDF filenames, SHA-256 hashes, and page counts match the independent source ground truth.

| Source ID | PDF | Pages | SHA-256 | Verification |
|---|---|---:|---|---|
| SRC-01 | 01_Acme_Office_Supplies.pdf | 1 | `c82cc80621a544f3d6c459b9c5a798bca87f54a9676072be06af509c454eef93` | MATCH |
| SRC-02 | 02_NovaTech_Consulting.pdf | 2 | `487516b79376132bbea226bc63427964ca71da0d19cdf73cf6b309b07502ab50` | MATCH |
| SRC-03 | 03_Blue_Cedar_Logistics.pdf | 1 | `2609d0891fb4dc02bcf8a5a3cc64918226ca04f7b993cefe7a611bf988dc859f` | MATCH |
| SRC-04 | 04_Orchid_Print_Studio.pdf | 1 | `63242b3f39af2b92e9e9b0300e2aeb6e50e974a3a4b10c5a062599481c9e3bda` | MATCH |
| SRC-05 | 05_Silverline_Equipment.pdf | 1 | `fba660393501d7a68bc3fed5763029e11edbdfa4f84a8a95e6a9fc5af5f7e9d8` | MATCH |
| SRC-06 | 06_Maple_Cloud_Services.pdf | 2 | `81cda58b69dbce6b5a034adcad7599668ff6783a051bd2554bc09d52429fdd93` | MATCH |
| SRC-07 | 07_Harbor_Facility_Care.pdf | 1 | `04d08aa4f17f7313fd1e030ed6d2de244d2200c5c8952ad41a0de8363d17380c` | MATCH |
| SRC-08 | 08_Cobalt_Industrial_Tools.pdf | 1 | `a95d84be21948cfe592f3353cf0c43a1c0001feeeb88a1158a654a31195aa772` | MATCH |
| SRC-09 | 09_Juniper_Design_Works.pdf | 1 | `b44620fa6c95c444b557319a1a9a32fcde4804fa8b6b30ca44be0daa4479c485` | MATCH |
| SRC-10 | 10_Atlas_Training_Solutions.pdf | 2 | `b1da4c78c2b5398cbf8c7c4158f3cac321e800a9910bd2bbc97c2c194b524445` | MATCH |

## Ten-document coverage

| Category | Documents |
|---|---:|
| jpg_invoice | 1 |
| mixed_pdf | 1 |
| multi_page_digital_pdf | 1 |
| multi_page_scanned_pdf | 1 |
| noisy_image | 1 |
| png_invoice | 1 |
| single_page_digital_pdf | 2 |
| single_page_scanned_pdf | 2 |

Source 01 and 03 were retained as one-page digital PDFs; source 02 was retained as the two-page digital PDF. The remaining seven samples are derived from sources 01–03 only. Both simulated single-page scans and the multi-page scan were verified to contain no embedded text. The mixed sample was verified to have a digital first page and image-only second page. The noise transform used seed 20261204; the seven transformation records and expected values are saved in the derived ground-truth JSON.

## Independent ground-truth methodology

Expected values were copied from `benchmarks/ground_truth/ocr_v02a_source_ground_truth.json` before extraction, including field-status metadata. The independent JSON was not modified. Expected-present values alone form field-accuracy denominators; known-absent values are checked separately, and unknown values are excluded and itemized. Dates were normalized to ISO, amounts compared as `Decimal`, currency symbols/names normalized to codes, vendor names compared after whitespace/case normalization, and invoice numbers compared after trimming only outer whitespace (preserving punctuation, case, and leading zeros). No fuzzy matching was used.

## Per-document extraction results

Raw text and every extracted field/confidence value are in `extraction_results.csv`; the complete per-field expected/actual comparisons are in `field_comparison.csv`.

| ID | File | Category | Pages expected/actual | Execution | Actual page modes | Extracted fields (value; confidence) | Error |
|---|---|---|---|---|---|---|---|
| B01 | 01_Acme_Office_Supplies.pdf | single_page_digital_pdf | 1 | 1 | success | p1:embedded_text | invoiceNumber='SYN-2026-0001' (conf=0.95); vendorName='Acme Office Supplies INVOICE' (conf=0.95); invoiceDate='2026-11-11' (conf=0.95); dueDate='2026-11-12' (conf=0.95); subtotal=750.0 (conf=0.93); taxAmount=75.0 (conf=0.98); totalAmount=825.0 (conf=0.73); currency='INR' (conf=0.9) |  |
| B02 | 03_Blue_Cedar_Logistics.pdf | single_page_digital_pdf | 1 | 1 | success | p1:embedded_text | invoiceNumber='SYN-2026-0003' (conf=0.95); vendorName='Blue Cedar Logistics' (conf=0.95); invoiceDate='2026-11-13' (conf=0.95); dueDate='2026-12-13' (conf=0.95); subtotal=2500.0 (conf=0.93); taxAmount=250.0 (conf=0.98); totalAmount=2750.0 (conf=0.73); currency='EUR' (conf=0.9) |  |
| B03 | 02_NovaTech_Consulting.pdf | multi_page_digital_pdf | 2 | 2 | success | p1:embedded_text, p2:embedded_text | invoiceNumber='SYN-2026-0002' (conf=0.95); vendorName='NovaTech Consulting Bill To: Example Research Buyer Test Accounts Payable Department' (conf=0.95); invoiceDate='2026-12-11' (conf=0.95); dueDate='2026-12-12' (conf=0.95); subtotal=1500.0 (conf=0.93); taxAmount=150.0 (conf=0.98); totalAmount=1650.0 (conf=0.73); currency='USD' (conf=0.9) |  |
| B04 | SRC-01_single_page_scan.pdf | single_page_scanned_pdf | 1 | 1 | failed | p1:ocr | invoiceNumber=None (conf=0.0); vendorName=None (conf=0.0); invoiceDate=None (conf=0.0); dueDate=None (conf=0.0); subtotal=None (conf=0.0); taxAmount=None (conf=0.0); totalAmount=None (conf=0.0); currency=None (conf=0.0) | Reader page errors: [{"page_number": 1, "error": "processing failed"}] |
| B05 | SRC-03_single_page_scan.pdf | single_page_scanned_pdf | 1 | 1 | failed | p1:ocr | invoiceNumber=None (conf=0.0); vendorName=None (conf=0.0); invoiceDate=None (conf=0.0); dueDate=None (conf=0.0); subtotal=None (conf=0.0); taxAmount=None (conf=0.0); totalAmount=None (conf=0.0); currency=None (conf=0.0) | Reader page errors: [{"page_number": 1, "error": "processing failed"}] |
| B06 | SRC-02_multi_page_scan.pdf | multi_page_scanned_pdf | 2 | 2 | failed | p1:ocr, p2:ocr | invoiceNumber=None (conf=0.0); vendorName=None (conf=0.0); invoiceDate=None (conf=0.0); dueDate=None (conf=0.0); subtotal=None (conf=0.0); taxAmount=None (conf=0.0); totalAmount=None (conf=0.0); currency=None (conf=0.0) | Reader page errors: [{"page_number": 1, "error": "processing failed"}, {"page_number": 2, "error": "processing failed"}] |
| B07 | SRC-02_mixed_digital_scanned.pdf | mixed_pdf | 2 | 2 | failed | p1:embedded_text, p2:ocr | invoiceNumber='SYN-2026-0002' (conf=0.95); vendorName='NovaTech Consulting Bill To: Example Research Buyer Test Accounts Payable Department' (conf=0.95); invoiceDate='2026-12-11' (conf=0.95); dueDate='2026-12-12' (conf=0.95); subtotal=None (conf=0.0); taxAmount=None (conf=0.0); totalAmount=None (conf=0.0); currency='USD' (conf=0.9) | Reader page errors: [{"page_number": 2, "error": "processing failed"}] |
| B08 | SRC-01_invoice.jpg | jpg_invoice | 1 | 1 | failed | p1:ocr | invoiceNumber=None (conf=None); vendorName=None (conf=None); invoiceDate=None (conf=None); dueDate=None (conf=None); subtotal=None (conf=None); taxAmount=None (conf=None); totalAmount=None (conf=None); currency=None (conf=None) | HTTPException: 500: Invoice file cannot be accessed. <- caused by TesseractNotFoundError: C:\Program Files\TessSSeract-OCR\tesseract.exe is not installed or it's not in your PATH. See README file for more information. |
| B09 | SRC-03_invoice.png | png_invoice | 1 | 1 | failed | p1:ocr | invoiceNumber=None (conf=None); vendorName=None (conf=None); invoiceDate=None (conf=None); dueDate=None (conf=None); subtotal=None (conf=None); taxAmount=None (conf=None); totalAmount=None (conf=None); currency=None (conf=None) | HTTPException: 500: Invoice file cannot be accessed. <- caused by TesseractNotFoundError: C:\Program Files\TessSSeract-OCR\tesseract.exe is not installed or it's not in your PATH. See README file for more information. |
| B10 | SRC-03_noisy_seed_20261204.png | noisy_image | 1 | 1 | failed | p1:ocr | invoiceNumber=None (conf=None); vendorName=None (conf=None); invoiceDate=None (conf=None); dueDate=None (conf=None); subtotal=None (conf=None); taxAmount=None (conf=None); totalAmount=None (conf=None); currency=None (conf=None) | HTTPException: 500: Invoice file cannot be accessed. <- caused by TesseractNotFoundError: C:\Program Files\TessSSeract-OCR\tesseract.exe is not installed or it's not in your PATH. See README file for more information. |

## Corrected metrics

- Document execution success: **30.00% (3/10)**
- Non-null field availability across all field slots: **36.25% (29/80)**
- Availability among expected-present fields: **36.25% (29/80)**
- Expected-present field accuracy: **28.75% (23/80)**
- Core-field accuracy (invoice number, vendor, invoice date, total): **25.00% (10/40)**
- Correctly absent fields: **N/A (0/0)**
- Documents with all four core fields correct: **10.00% (1/10)**
- Missing expected fields: **51**
- Incorrect extracted fields: **6**
- Unexpected extracted fields: **0**
- Unknown ground-truth fields excluded from accuracy: **0**

| Expected-present field | Accuracy (correct / expected-present denominator) |
|---|---|
| invoiceNumber | 40.00% (4/10) |
| vendorName | 10.00% (1/10) |
| invoiceDate | 20.00% (2/10) |
| dueDate | 30.00% (3/10) |
| subtotal | 30.00% (3/10) |
| taxAmount | 30.00% (3/10) |
| totalAmount | 30.00% (3/10) |
| currency | 40.00% (4/10) |

## Processing durations

Durations are wall-clock milliseconds. Total offline time covers the reader plus parser call, including per-document wrapper overhead. Values are measured in this run and are not hardware-independent.

| Document type | N | Reader total ms | Reader mean ms | Parser total ms | Parser mean ms | Total offline ms | Total mean ms |
|---|---:|---:|---:|---:|---:|---:|---:|
| jpg | 1 | 6721.512 | 6721.512 | 0.000 | 0.000 | 6724.062 | 6724.062 |
| pdf | 7 | 66332.128 | 9476.018 | 68.275 | 9.754 | 66413.174 | 9487.596 |
| png | 2 | 15585.408 | 7792.704 | 0.000 | 0.000 | 15608.810 | 7804.405 |

## Extraction failures and limitations

- B04: Reader page errors: [{"page_number": 1, "error": "processing failed"}]
- B05: Reader page errors: [{"page_number": 1, "error": "processing failed"}]
- B06: Reader page errors: [{"page_number": 1, "error": "processing failed"}, {"page_number": 2, "error": "processing failed"}]
- B07: Reader page errors: [{"page_number": 2, "error": "processing failed"}]
- B08: HTTPException: 500: Invoice file cannot be accessed. <- caused by TesseractNotFoundError: C:\Program Files\TessSSeract-OCR\tesseract.exe is not installed or it's not in your PATH. See README file for more information.
- B09: HTTPException: 500: Invoice file cannot be accessed. <- caused by TesseractNotFoundError: C:\Program Files\TessSSeract-OCR\tesseract.exe is not installed or it's not in your PATH. See README file for more information.
- B10: HTTPException: 500: Invoice file cannot be accessed. <- caused by TesseractNotFoundError: C:\Program Files\TessSSeract-OCR\tesseract.exe is not installed or it's not in your PATH. See README file for more information.

Limitations: the benchmark contains ten fictional synthetic documents and does not establish production/generalization accuracy. OCR and parser confidence values are the application's existing heuristics, not calibrated probabilities. Tesseract was found on PATH at `C:\Program Files\Tesseract-OCR\tesseract.EXE` (tesseract v5.5.3.20260724), but backend configuration points to `C:\Program Files\TessSSeract-OCR\tesseract.exe`; invoking that configured command failed: unavailable: TesseractNotFoundError: C:\Program Files\TessSSeract-OCR\tesseract.exe is not installed or it's not in your PATH. See README file for more information.. The runtime configuration was not changed. Versions used: Python 3.12.5, PyMuPDF 1.28.0, Pillow 12.3.0, OpenCV 5.0.0, NumPy 2.4.6, pytesseract 0.3.13.

## Evidence and modified-file inventory

- `benchmarks/results/ocr_validation_v2/benchmark_manifest.json`
- `benchmarks/results/ocr_validation_v2/extraction_results.csv`
- `benchmarks/results/ocr_validation_v2/field_comparison.csv`
- `benchmarks/results/ocr_validation_v2/validation_summary.json`
- `benchmarks/results/ocr_validation_v2/processing_timings.csv`
- `benchmarks/results/ocr_validation_v2/OCR-V02A_VALIDATION_REPORT.md`
- Preserved/updated benchmark harness: `benchmarks/ocr_v02a_validation_script.py`
- Derived expectations: `benchmarks/ground_truth/ocr_v02a_derived_ground_truth.json`
- Seven derived samples: listed with SHA-256 and transformation parameters in `benchmark_manifest.json`.
- Ten authorized source PDFs: extracted into `benchmarks/samples/digital_pdf/`; the independent source ground truth was byte-identical and not overwritten.

## Restrictions compliance

No application code, application configuration, package, ML model, Angular code, or prior `ocr_validation_v1` evidence was changed. No database or live API was accessed, the FastAPI application was not started, and no file under `uploads/invoices/` was accessed. No old invoice files were overwritten or deleted. Only the ten authorized sources and the agreed seven derived documents were benchmarked; the other seven originals remain reserve samples.
