# Offline synthetic payment dataset generator

This generator creates synthetic records and calculates the approved
13-feature contract without PDF, OCR, API calls or database access.
The output is constructed evidence, not independently verified real-world
payment history. It is not a production performance or prevalence estimate.

## Small pilot

From the repository root, using the project's Python environment:

```powershell
python scripts\generate_synthetic_payment_dataset.py --output data\synthetic\duplicate_payment_expanded_v2_90_pilot --seed 20261129
```

The default is 90 cases: 13 per scenario except 12 edge cases. The output directory must not
already exist. Neither existing pilot directory, its contents nor its
ancestors can be used as output. Characteristics are drawn independently
from the randomly selected chronological window, so scenario and subtype
counts in the splits are not guaranteed.

Individual counts can be changed with `--count partial=3` (repeat the option
for other scenarios). `--target-counts` selects the planned 1,000-case
configuration; run it only after review. The seed and counts are in the
manifest. Counts may be zero, but at least one case is required.

## Files and compatibility

The output contains source CSVs, `pairs.csv`, `evidence_metadata.csv`,
`event_timeline.csv`, `predictive_pair_features.csv`, separate
`uncertain_pairs.csv` and `ineligible_pairs.csv`, a manifest and a validation
report. `prepared\binary_train.csv`, `binary_validation.csv` and
`binary_test.csv` use the existing training schema; only eligible binary
cases are included. Eligible uncertain cases have feature rows but are
excluded from binary splits. Voided selected payments have no feature row.

The existing training scripts default to the old pilot paths and fixed model
output paths. Do not execute them against this output without a separately
reviewed path/CLI adaptation; the prepared schema is compatible, but this
generator does not change those scripts or models.

## Semantics and limitations

Each case has explicit synthetic obligation, authorization or duplicate
evidence, two distinct settlement events and a decision date. Cases are
connected by supplier identity, normalized supplier name, invoice, source
document, payment, allocation, obligation and settlement identifiers.
Connected groups cannot span split windows, and decision dates are ordered
train before validation before test. Case-level scenario choices are made
before the time window is drawn; no group is split to balance quotas.

The snapshot uses timezone-aware UTC event effective and availability
timestamps. A record is visible only when both are on or before the decision
timestamp. Payment dates remain dates, as in production. The sample uses fixed
2024, 2025 and 2026 windows and production
allocation validation also rejects dates later than the executing system's
current date. Adjust time-window design in a separately reviewed change if
intraday ordering or different calendar ranges are needed.

For eligible cases, the existing production allocation validator checks every
active sibling; voided siblings are excluded. The shared invoice and payment
feature functions calculate features from the resulting snapshot. The current
production API reads current state, not a historical snapshot. A reversal in
this synthetic cohort has explicit settlement, reversal and application-void
events; a void is not asserted to prove a bank refund.

The validation report includes split, scenario and feature distributions,
partial/duplicate feature overlaps, coverage warnings and exact opposite-label
feature-vector collisions. Collisions are reported rather than relabelled.

This generator is intentionally a small family of templates. Its case counts,
labels and grouped chronological split are useful for controlled tests but do
not ensure representative scenario diversity, independent real-world
evidence, calibrated probabilities or adequate statistical power. The
approved features compare invoice-level payment aggregates rather than the
selected payment amounts and dates.
