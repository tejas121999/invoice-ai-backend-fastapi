# Duplicate risk dashboard check

`POST /api/predictions/duplicate-payment/check` requires a bearer token and
takes no request body. Authenticated users share access to organizational
records. The check is on demand and does not persist predictions or change
payments, allocations, or audit records.

The response contains a UTC completion timestamp, `complete`, the counts
`eligible_payments`, `evaluated_payment_pairs`, and
`potential_duplicate_pairs`, a probability warning, and `pairs`. Each returned
pair includes payment, allocation, and invoice identifiers, invoice number,
vendor, payment amount, currency, and date for each side; both model results;
and `missing_feature_inputs`. Invoice number and vendor may be null. Monetary
amounts are decimal strings. Only pairs for which either model reports
`Duplicate` are returned. Predictions are preliminary indicators requiring
human investigation, not confirmed duplicates.

Candidates are validated against the existing allocation eligibility rules.
Distinct eligible payments are paired once in allocation-ID order, including
payments for the same invoice. Zero or one eligible payment results in zero
evaluated pairs without loading models. Counts describe the current complete
evaluation, not historical evaluations.

`DUPLICATE_CHECK_MAX_PAIRS` is a positive configuration integer, defaulting to
1000; this is a provisional demonstration limit, not a performance benchmark.
The check also scans at most `2 * DUPLICATE_CHECK_MAX_PAIRS + 2` allocation
rows, including voided and invalid rows, to bound candidate and sibling work.
Exceeding either limit fails explicitly before prediction; no results are
truncated. The pair-limit error reports lower bounds rather than claiming
complete counts when scanning stops early.

HTTP 422 errors use `DUPLICATE_CHECK_LIMIT_EXCEEDED` or
`DUPLICATE_CHECK_CANDIDATE_SCAN_LIMIT_EXCEEDED` in `detail.code`. Multiple
eligible allocations for one payment return HTTP 409 with
`DUPLICATE_CHECK_INCONSISTENT_ALLOCATIONS`. Pair validation, model loading,
and inference errors propagate as errors; no partial success is returned.
Evaluation uses a separate PostgreSQL read-only repeatable-read transaction
after authentication. PostgreSQL-specific behavior and performance require
separate integration verification.
