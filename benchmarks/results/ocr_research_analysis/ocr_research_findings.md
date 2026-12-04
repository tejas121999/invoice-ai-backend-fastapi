# OCR-V03 Research Findings

## Evidence reconciliation and method

The saved v2 (environment-failure baseline) and v3 (corrected configuration) extraction, field-comparison and timing CSVs were independently reconciled against both manifests and independent ground truth. All 10 source PDF hashes and page counts match; all 10 benchmark sample hashes match both manifests. All 10 document IDs, source lineage and expected values agree; 80 unique field comparisons per run were independently reclassified using ISO dates, Decimal amounts, whitespace/case-normalized vendors, currency codes and invoice numbers preserving punctuation/zeros. Saved summary numerators, denominators and percentages agree with recalculated CSV values. The v2 evidence hashes match the v3 baseline record. Source ground-truth SHA-256: `674816fea1b42ac7102ae3eab0d7d7315c275e53a8e5747fd14e9d4e2740b1f9`.

The ten benchmark documents reuse **3 distinct source invoices**, not ten independent layouts. Transformation-derived samples are correlated. No OCR extraction was rerun for this research analysis.

## Recalculated benchmark summary

| Metric | v2 baseline | v3 corrected |
| --- | --- | --- |
| Document execution | 3/10 (30.00%) | 10/10 (100.00%) |
| Non-null field availability | 29/80 (36.25%) | 80/80 (100.00%) |
| Expected-present field availability | 29/80 (36.25%) | 80/80 (100.00%) |
| Expected-present field accuracy | 23/80 (28.75%) | 68/80 (85.00%) |
| Core-field accuracy | 10/40 (25.00%) | 31/40 (77.50%) |
| Correctly absent fields | 0/0 (N/A) | 0/0 (N/A) |
| All four core fields correct | 1/10 (10.00%) | 4/10 (40.00%) |
| Missing expected fields | 51/80 (63.75%) | 0/80 (0.00%) |
| Incorrect extracted fields | 6/80 (7.50%) | 12/80 (15.00%) |
| Unexpected extracted fields | 0/0 (N/A) | 0/0 (N/A) |
| Unknown ground-truth fields | 0/80 (0.00%) | 0/80 (0.00%) |

The baseline had a misconfigured executable; the corrected run removed that environment failure. This is not an OCR algorithm improvement. A non-null extraction and successful execution are not evidence of correctness.

## Per-field accuracy

| Field | v2 accuracy | v3 accuracy |
| --- | --- | --- |
| invoiceNumber | 4/10 (40.00%) | 10/10 (100.00%) |
| vendorName | 1/10 (10.00%) | 4/10 (40.00%) |
| invoiceDate | 2/10 (20.00%) | 7/10 (70.00%) |
| dueDate | 3/10 (30.00%) | 7/10 (70.00%) |
| subtotal | 3/10 (30.00%) | 10/10 (100.00%) |
| taxAmount | 3/10 (30.00%) | 10/10 (100.00%) |
| totalAmount | 3/10 (30.00%) | 10/10 (100.00%) |
| currency | 4/10 (40.00%) | 10/10 (100.00%) |

## Accuracy by document category

| Category | Execution | All fields | Core fields |
| --- | --- | --- | --- |
| Single-page digital PDF | 2/2 (100.00%) | 14/16 (87.50%) | 7/8 (87.50%) |
| Multi-page digital PDF | 1/1 (100.00%) | 6/8 (75.00%) | 2/4 (50.00%) |
| Single-page simulated scan | 2/2 (100.00%) | 14/16 (87.50%) | 7/8 (87.50%) |
| Multi-page simulated scan | 1/1 (100.00%) | 6/8 (75.00%) | 2/4 (50.00%) |
| Mixed PDF | 1/1 (100.00%) | 6/8 (75.00%) | 2/4 (50.00%) |
| JPG invoice | 1/1 (100.00%) | 6/8 (75.00%) | 3/4 (75.00%) |
| PNG invoice | 1/1 (100.00%) | 8/8 (100.00%) | 4/4 (100.00%) |
| Noisy image | 1/1 (100.00%) | 8/8 (100.00%) | 4/4 (100.00%) |

Category sample sizes are one or two documents; these correlated synthetic samples do not establish population accuracy.

## Complete error analysis

| ID / source / category | Field | Expected | Actual | Confidence | Relevant raw text | Classification and impact |
| --- | --- | --- | --- | --- | --- | --- |
| B01 / SRC-01 / single_page_digital_pdf | vendorName | Acme Office Supplies | Acme Office Supplies INVOICE | 0.95 | Vendor Name: Acme Office Supplies \| INVOICE \| Invoice Number              SYN-2026-0001 | Field parsing: vendor continuation includes unrelated lines; May change vendorSimilarity when an incorrect extracted value is used; reviewed vendor takes precedence in the production adapter. |
| B01 / SRC-01 / single_page_digital_pdf | dueDate | 2026-12-11 | 2026-11-12 | 0.95 | Due Date                    2026-12-11 | Date normalization: year-first day/month reversal; Due date is not a direct input to the approved 13-feature production model; incorrect dates could affect downstream scheduling or review. |
| B03 / SRC-02 / multi_page_digital_pdf | vendorName | NovaTech Consulting | NovaTech Consulting Bill To: Example Research Buyer Test Accounts Payable Department | 0.95 | Vendor Name: NovaTech Consulting \| Bill To: Example Research Buyer \| Test Accounts Payable Department | Field parsing: vendor continuation includes unrelated lines; May change vendorSimilarity when an incorrect extracted value is used; reviewed vendor takes precedence in the production adapter. |
| B03 / SRC-02 / multi_page_digital_pdf | invoiceDate | 2026-11-12 | 2026-12-11 | 0.95 | Invoice Date                 2026-11-12 | Date normalization: year-first day/month reversal; May change dateDifferenceDays when an uncorrected invoice date is used. |
| B04 / SRC-01 / single_page_scanned_pdf | vendorName | Acme Office Supplies | Acme Office Supplies INVOICE | 0.95 | Vendor Name: Acme Office Supplies \| INVOICE \| Invoice Number SYN-2026-0001 | Field parsing: vendor continuation includes unrelated lines; May change vendorSimilarity when an incorrect extracted value is used; reviewed vendor takes precedence in the production adapter. |
| B04 / SRC-01 / single_page_scanned_pdf | dueDate | 2026-12-11 | 2026-11-12 | 0.95 | Due Date 2026-12-11 | Date normalization: year-first day/month reversal; Due date is not a direct input to the approved 13-feature production model; incorrect dates could affect downstream scheduling or review. |
| B06 / SRC-02 / multi_page_scanned_pdf | vendorName | NovaTech Consulting | NovaTech Consulting Bill To: Example Research Buyer Test Accounts Payable Department | 0.95 | Vendor Name: NovaTech Consulting \| Bill To: Example Research Buyer \| Test Accounts Payable Department | Field parsing: vendor continuation includes unrelated lines; May change vendorSimilarity when an incorrect extracted value is used; reviewed vendor takes precedence in the production adapter. |
| B06 / SRC-02 / multi_page_scanned_pdf | invoiceDate | 2026-11-12 | 2026-12-11 | 0.95 | Invoice Date 2026-11-12 | Date normalization: year-first day/month reversal; May change dateDifferenceDays when an uncorrected invoice date is used. |
| B07 / SRC-02 / mixed_pdf | vendorName | NovaTech Consulting | NovaTech Consulting Bill To: Example Research Buyer Test Accounts Payable Department | 0.95 | Vendor Name: NovaTech Consulting \| Bill To: Example Research Buyer \| Test Accounts Payable Department | Field parsing: vendor continuation includes unrelated lines; May change vendorSimilarity when an incorrect extracted value is used; reviewed vendor takes precedence in the production adapter. |
| B07 / SRC-02 / mixed_pdf | invoiceDate | 2026-11-12 | 2026-12-11 | 0.95 | Invoice Date                 2026-11-12 | Date normalization: year-first day/month reversal; May change dateDifferenceDays when an uncorrected invoice date is used. |
| B08 / SRC-01 / jpg_invoice | vendorName | Acme Office Supplies | Acme Office Supplies INVOICE | 0.95 | Vendor Name: Acme Office Supplies \| INVOICE \| Invoice Number SYN-2026-0001 | Field parsing: vendor continuation includes unrelated lines; May change vendorSimilarity when an incorrect extracted value is used; reviewed vendor takes precedence in the production adapter. |
| B08 / SRC-01 / jpg_invoice | dueDate | 2026-12-11 | 2026-11-12 | 0.95 | Due Date 2026-12-11 | Date normalization: year-first day/month reversal; Due date is not a direct input to the approved 13-feature production model; incorrect dates could affect downstream scheduling or review. |

All 12 expected values are present in their corresponding raw text. Six vendor errors involve the parser's continuation logic joining non-vendor lines; this is supported by the raw sequence and `app/utils/invoice_parser.py` `extract_vendor_name`. The visible ordering can be associated with embedded-text or OCR layout, but evidence does not establish a separate layout root cause. Six date errors contain intact ISO strings. The parser `parse_date_value` uses `dateutil` with `dayfirst=True`; an isolated dateutil check reproduces the saved reversals for both `2026-12-11` and `2026-11-12`. The benchmark's own ISO normalization preserves the dates; the mismatch is upstream in parser date conversion. Because the intended values are present in raw text, none of these 12 errors is evidenced as a character-recognition error. Confidence 0.95 is a heuristic, not a calibrated probability.

## Processing performance

| ID | Category | Page modes | Reader ms | Parser ms | Total ms |
| --- | --- | --- | --- | --- | --- |
| B01 | single_page_digital_pdf | embedded_text | 13.01 | 28.04 | 42.94 |
| B02 | single_page_digital_pdf | embedded_text | 15.35 | 3.17 | 19.84 |
| B03 | multi_page_digital_pdf | embedded_text;embedded_text | 20.58 | 1.89 | 24.91 |
| B04 | single_page_scanned_pdf | ocr | 13211.54 | 2.77 | 13215.24 |
| B05 | single_page_scanned_pdf | ocr | 12971.62 | 1.84 | 12974.99 |
| B06 | multi_page_scanned_pdf | ocr;ocr | 24934.15 | 4.63 | 24940.22 |
| B07 | mixed_pdf | embedded_text;ocr | 14374.11 | 4.63 | 14380.27 |
| B08 | jpg_invoice | ocr | 8199.99 | 2.59 | 8203.62 |
| B09 | png_invoice | ocr | 7666.87 | 1.94 | 7670.31 |
| B10 | noisy_image | ocr | 7764.50 | 1.60 | 7780.02 |

| Group | n | Mean ms | Median ms | Min ms | Max ms |
| --- | --- | --- | --- | --- | --- |
| Single-page digital PDF | 2 | 31.39 | 31.39 | 19.84 | 42.94 |
| Multi-page digital PDF | 1 | 24.91 | 24.91 | 24.91 | 24.91 |
| Single-page simulated scan | 2 | 13095.11 | 13095.11 | 12974.99 | 13215.24 |
| Multi-page simulated scan | 1 | 24940.22 | 24940.22 | 24940.22 | 24940.22 |
| Mixed PDF | 1 | 14380.27 | 14380.27 | 14380.27 | 14380.27 |
| JPG invoice | 1 | 8203.62 | 8203.62 | 8203.62 | 8203.62 |
| PNG invoice | 1 | 7670.31 | 7670.31 | 7670.31 | 7670.31 |
| Noisy image | 1 | 7780.02 | 7780.02 | 7780.02 | 7780.02 |
| Embedded-text only | 3 | 29.23 | 24.91 | 19.84 | 42.94 |
| OCR-dependent (includes mixed) | 7 | 12737.81 | 12974.99 | 7670.31 | 24940.22 |
| All documents | 10 | 8925.24 | 7991.82 | 19.84 | 24940.22 |

Slowest: **B06**, multi_page_scanned_pdf, 24940.22 ms. Across all ten documents the measured reader stage totals 89171.73 ms versus parser 53.09 ms. Reader time is the dominant measured stage, but it combines loading, embedded-text extraction, rendering, preprocessing and OCR as applicable: individual OCR/substage durations cannot be derived from these CSVs. Totals include wrapper overhead. The mixed sample contains both embedded and OCR pages, while the pure digital group uses embedded text only. These are single-run offline measurements, not production API response times. Failed v2 OCR and corrected v3 timings are not an algorithm-performance comparison.

## Duplicate-payment research implications

In the production feature adapter, reviewed vendor names take priority when available; otherwise extracted vendor names can contribute to `vendorSimilarity`. Invoice dates use reviewed values where available with an extracted-value fallback and directly contribute to `dateDifferenceDays`. Thus the observed vendor and invoice-date errors could change features and downstream risk assessments; no change in an actual prediction or ML accuracy was measured here. Due date is carried into invoice records but is not a direct input to the approved 13-feature production vector or its invoice pair formula; indirect scheduling/review effects are possible but not measured. See `app/services/production_pair_feature_adapter.py`, `app/services/pair_feature_engineering_service.py`, and `docs/payment_prediction_feature_mapping.md`. The documented pilot contract additionally includes vendor-frequency features, but they are not part of the production 13-feature vector. Human review before downstream analysis can identify and correct errors; it is not shown to eliminate them.

## Research limitations

- Ten synthetic documents represent only three distinct source invoices and share layouts and fields.
- Scans are rasterized simulations, not physical scans; noise is synthetic.
- The recorded configuration used English-only OCR.
- All 80 selected expected fields are present; known-absent optional fields are 0/0 and cannot be evaluated.
- Heuristic confidence is not calibrated; repeated single-run timing is not a performance distribution.
- There is no direct measurement of how these errors change downstream ML accuracy, and no real-world generalization is justified.

## Recommendation

For dissertation acceptance, explicitly retain the 12 error cases and limitations; no evidence correction is required for internal consistency. If the system is to be used beyond the controlled benchmark, date interpretation and vendor continuation warrant correction and separate validation before relying on unreviewed output. This recommendation is not an implementation or proof of production readiness.
