# OCR-V04 Final Acceptance Report

## Final verdict: PASS WITH DOCUMENTED LIMITATIONS

The OCR validation workstream is accepted for the documented synthetic research
benchmark and dissertation reporting. This is not a claim of production
readiness, perfect character recognition, or verified end-to-end integration.

## 1. Objectives

Close the accepted OCR validation workstream by verifying and consolidating
existing evidence, recording extraction and research limitations, and
identifying review-to-feature scenarios for the existing final end-to-end
testing phase. No OCR benchmark was rerun for this acceptance.

## 2. Completed task inventory

| Task | Accepted scope and evidence status |
|---|---|
| OCR-V01 | Initial OCR work accepted as previously reported. The inspected evidence inventory does not establish a separate OCR-V01 results directory. |
| OCR-V02 | Preliminary four-document validation preserved in `ocr_validation_v1`. Its reported 4/4 execution success is not a reliable independent expected-present accuracy measure: the report describes establishing values after extraction and treats unreadable fields as absent. Do not use its 32/32 match claim as final OCR accuracy. |
| OCR-V02A | Independent synthetic source ground truth, ten-document coverage and corrected metrics prepared. The initial v2 run recorded the Tesseract configuration failure. |
| OCR-V02A-FIX | The local executable-path configuration was corrected and the same benchmark was rerun as v3; this was not an OCR algorithm improvement. |
| OCR-V03 | Saved v2/v3 evidence was reconciled and research tables, figures, error analysis, performance analysis and the reproducible analysis script were produced. |
| OCR-V04 | This read-only acceptance and documentation review. |

## 3. Benchmark methodology

The final corrected result is `ocr_validation_v3`, not the preliminary v1 or
failed-environment v2 run. The independent source JSON identifies ten
authorized synthetic PDFs. Sources 01, 02 and 03 supplied the ten benchmark
documents: two single-page digital PDFs, one multi-page digital PDF, two
single-page simulated scanned PDFs, one multi-page simulated scanned PDF, one
mixed digital/scanned PDF, one JPG, one PNG and one noisy image. Seven of the
ten are derived transformations; the remaining seven original source PDFs are
reserve samples and were not additional benchmark cases.

The expected eight invoice fields were inherited from independent source
ground truth before extraction. Dates were normalized to ISO format, amounts
were compared as decimals, currency codes and vendor whitespace/case were
normalized, and invoice numbers retained meaningful characters and leading
zeros. No fuzzy matching was used. Missing expected values were not treated as
correct; genuinely unknown values were excluded, and known-absent fields were
separately evaluated.

For this acceptance, the preserved OCR-V03 reconciliation functions were
invoked read-only against the saved CSVs and manifests. They verified 10/10
authorized source PDF hashes and page counts; 10/10 benchmark document hashes;
source-to-derived expected values and transformation lineage; and 80 unique
field comparisons per v2/v3 run. The v2 evidence hashes match the baseline
hashes recorded by the v3 manifest. The v3 saved results and summaries reconcile
with their CSV records; the v3 manifest does not supply independent hashes for
every v3 output file. Both independent and derived ground-truth file hashes
match the v3 manifest. All listed evidence files were readable. No application,
database, API, or OCR extraction was run.

## 4. Final accepted metrics

| Measure | Corrected v3 result |
|---|---:|
| Document execution | 10/10 (100%) |
| Non-null field availability | 80/80 (100%) |
| Expected-present field accuracy | 68/80 (85%) |
| Core-field accuracy: invoice number, vendor, invoice date, total | 31/40 (77.5%) |
| Documents with all four core fields correct | 4/10 (40%) |
| Missing expected fields | 0/80 |
| Incorrect extracted fields | 12/80 |
| Correctly absent fields | 0/0 (not applicable) |
| Unknown expected fields excluded | 0/80 |

All values were checked against the saved CSV records and OCR-V03 tables.
Execution and non-null availability do not imply correct extracted values.
The v2 environment-failure baseline was 3/10 successful documents and 23/80
correct expected-present fields; comparing it to v3 reflects configuration
restoration rather than an OCR algorithm change.

### Single-run offline performance

| Total offline duration statistic | Milliseconds |
|---|---:|
| Mean | 8,925.24 |
| Median | 7,991.82 |
| Minimum | 19.84 |
| Maximum | 24,940.22 |

The slowest case was B06, the two-page simulated scan. Reading was the dominant
measured stage in aggregate, but it includes multiple activities and the
saved timing CSV does not isolate individual OCR substage durations. These
are single-run offline timings, not production API response times.

## 5. Evidence inventory

Paths below are relative to this report.

- Preliminary v1: [manifest](../ocr_validation_v1/benchmark_manifest.json),
  [extraction results](../ocr_validation_v1/extraction_results.csv),
  [field comparison](../ocr_validation_v1/field_comparison.csv),
  [summary](../ocr_validation_v1/validation_summary.json),
  [OCR-V02 report](../ocr_validation_v1/OCR-V02_VALIDATION_REPORT.md), and
  [summary text](../ocr_validation_v1/SUMMARY.txt).
- Initial v2: [manifest](../ocr_validation_v2/benchmark_manifest.json),
  [extraction results](../ocr_validation_v2/extraction_results.csv),
  [field comparison](../ocr_validation_v2/field_comparison.csv),
  [summary](../ocr_validation_v2/validation_summary.json),
  [timings](../ocr_validation_v2/processing_timings.csv), and
  [OCR-V02A report](../ocr_validation_v2/OCR-V02A_VALIDATION_REPORT.md).
- Corrected v3: [manifest](../ocr_validation_v3/benchmark_manifest.json),
  [extraction results](../ocr_validation_v3/extraction_results.csv),
  [field comparison](../ocr_validation_v3/field_comparison.csv),
  [summary](../ocr_validation_v3/validation_summary.json),
  [timings](../ocr_validation_v3/processing_timings.csv), and
  [OCR-V02A-FIX report](../ocr_validation_v3/OCR-V02A_FIX_VALIDATION_REPORT.md).
- Ground truth: [independent source JSON](../../ground_truth/ocr_v02a_source_ground_truth.json)
  and [derived JSON](../../ground_truth/ocr_v02a_derived_ground_truth.json).
  The preserved [benchmark script](../../ocr_v02a_validation_script.py)
  documents the extraction and comparison procedure.
- OCR-V03 tables: [benchmark summary](table1_ocr_benchmark_summary.csv),
  [field accuracy](table2_field_accuracy.csv),
  [category accuracy](table3_document_category_accuracy.csv),
  [error analysis](table4_extraction_error_analysis.csv), and
  [processing performance](table5_processing_performance.csv).
- OCR-V03 figures: [field accuracy](figure1_ocr_field_accuracy.png),
  [category accuracy](figure2_ocr_accuracy_by_document_category.png), and
  [processing duration](figure3_ocr_processing_duration.png). All three PNGs
  are readable and have approximately 300 DPI metadata.
- OCR-V03 reports and reproducibility: [research findings](ocr_research_findings.md),
  [completion report](OCR-V03_COMPLETION_REPORT.md), and
  [analysis script](ocr_v03_analysis.py).

The v1, v2 and v3 directories each contained six readable expected evidence
files; the OCR-V03 directory contained all five tables, three figures, two
reports and the analysis script.

## 6. Confirmed extraction limitations

The saved corrected comparisons contain **six vendor-name errors**, **three
invoice-date errors**, and **three due-date errors**, with no missing expected
fields. Each incorrect value carried heuristic confidence **0.95**.

- Vendor continuation appended `INVOICE` or buyer/account lines to otherwise
  correct vendor names. The continuation behavior is visible in the read-only
  [parser implementation](../../../app/utils/invoice_parser.py) and saved
  raw text.
- ISO dates `2026-11-12` and `2026-12-11` were interpreted with reversed
  month/day in the affected records. The parser uses dateutil with
  `dayfirst=True`; OCR-V03 independently reproduced the observed conversions.
- The expected values are present in the saved raw text for all twelve errors.
  These observations support parser/normalization limitations; they do not
  prove perfect OCR recognition on the documents or on other inputs.

The complete twelve cases, raw excerpts, confidence and potential impacts are
in the [error-analysis table](table4_extraction_error_analysis.csv). Heuristic
confidence is not a calibrated probability.

## 7. Human review and ML integration implications

Read-only inspection found the following implementation paths:

1. [`update_invoice_review`](../../../app/repositories/invoice_repository.py)
   accepts reviewed `vendorName` and `invoiceDate`, stores reviewed fields in
   `reviewedFieldsJson` and `reviewedData`, marks the extraction reviewed, and
   updates the corresponding scalar fields. It flushes through the existing
   transaction; the service handles the surrounding review workflow.
2. The production adapter's `_reviewed_value`, `_resolved_value` and
   `_production_invoice_record` in
   [production_pair_feature_adapter.py](../../../app/services/production_pair_feature_adapter.py)
   select reviewed vendor and invoice-date values when available, with
   existing fallback behavior for missing reviewed values.
3. `_vendor_name` and `generate_invoice_pair_features` in
   [pair_feature_engineering_service.py](../../../app/services/pair_feature_engineering_service.py)
   use reviewed vendor name in `vendorSimilarity` and the resolved invoice
   date in `dateDifferenceDays`. The
   [production feature mapping](../../../docs/payment_prediction_feature_mapping.md)
   documents the approved 13-feature vector. Due date is carried in the
   invoice record but is not a direct input to that vector.

Consequently, uncorrected vendor or invoice-date values may change downstream
features; this benchmark did not measure an actual effect on ML predictions.
Review can identify and correct errors but is not demonstrated to eliminate
all errors. The inspection confirms a code path, not runtime persistence or
end-to-end correctness. No confirmed integration blocker was established by
this read-only review.

## 8. Required final end-to-end testing scenarios

The following are acceptance scenarios for the existing final end-to-end
testing phase, not tests performed here:

1. With an authorized synthetic invoice containing a vendor continuation
   error, review the vendor, save it, reload it and verify reviewed JSON and
   scalar values persist. Confirm the production pair feature calculation uses
   the reviewed vendor for `vendorSimilarity`.
2. With an authorized synthetic invoice containing an ISO invoice-date
   reversal, review and save the correct date, reload it and verify the
   production pair calculation uses the corrected value for
   `dateDifferenceDays`.
3. Verify the documented fallback when reviewed vendor/date values are absent,
   distinguish reviewed and extracted values, and confirm review validation
   and transaction outcomes are surfaced to the user.
4. Verify the workflow with appropriate reviewed financial fields and
   currencies, and confirm a due-date correction is not directly added to the
   approved ML feature vector.
5. Record reviewer-visible errors, audit/transaction behavior and feature
   outputs without treating human review as a guarantee of perfect results.

## 9. Dissertation reporting guidance and limitations

Use the corrected v3 results and explicitly describe their independent source
ground truth, denominators, raw evidence, transformations and uncertainty.
Distinguish v1's preliminary findings and v2's configuration failure from v3.
Do not present the configuration correction as an algorithmic improvement.

- The ten documents are derived from only three original synthetic invoices,
  so they are not ten independent invoice layouts.
- Scanned PDFs are rasterized simulations, not genuine physical scans; category
  sample sizes are one or two.
- OCR was configured for English only.
- The selected documents contain no known-absent optional fields, so the
  correctly-absent measure is 0/0 and not evaluable.
- Heuristic confidence values are not calibrated probabilities.
- Performance is based on one offline run and is not an API latency estimate.
- No direct measurement of downstream ML accuracy degradation was performed.
- Results do not justify real-world population or production-readiness claims.

Vendor-continuation and ISO date-interpretation improvements are future work
unless a separately authorized end-to-end test establishes an essential
integration blocker. Preserve the current errors and limitations in any
dissertation discussion.

## 10. Acceptance and restriction compliance

**PASS WITH DOCUMENTED LIMITATIONS.** Evidence and analysis are sufficient to
close this OCR research validation workstream, conditional on accurately
reporting the limitations above. Runtime review-to-feature integration remains
an explicit final end-to-end acceptance scenario.

The only new file created by OCR-V04 is this report. Existing evidence, source
and derived ground truth, benchmark samples, application code, configuration,
models and prior reports were not modified. No benchmark was executed; no
database, API, application startup, package installation, Angular change,
payment or dashboard change, or ML retraining was performed.
