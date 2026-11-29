# Production duplicate-payment feature mapping

The adapter validates the selected allocation pair and uses the same
`generate_invoice_pair_features` and `generate_payment_pair_features` functions
used by `scripts/generate_predictive_pair_features.py` to prepare training
data. The order below is the model input order. Each allocation and payment is
independently identified. Payment-based aggregate features use all eligible
allocations on each invoice, as the training formulas do.

| Feature | Production inputs and training calculation | Result type |
|---|---|---|
| vendorSimilarity | Reviewed vendor name, otherwise extracted vendor; normalized text similarity. Missing text yields 0. | float |
| invoiceNumberSimilarity | Reviewed invoice number, otherwise extracted number; normalized text similarity. Missing text yields 0. | float |
| exactAmountMatch | Explicit reviewed totals; exact Decimal equality when currencies match. | bool |
| amountDifference | Absolute difference between reviewed totals when currencies match. | Decimal or null |
| amountSimilarity | `1 - abs(a-b)/max(abs(a),abs(b))`, bounded to 0–1 and rounded to four places; same currency required. | float or null |
| dateDifferenceDays | Absolute day difference of invoice dates, not payment dates. | int or null |
| currencyMatch | Explicit reviewed currencies, stripped and uppercased, compared for equality. | bool |
| paymentTermsSimilarity | Normalized similarity of reviewed or extracted payment terms. | float or null |
| paidAmountMatch | Exact equality of eligible invoice allocation totals. | bool or null |
| paidAmountSimilarity | Similarity of eligible invoice allocation totals, using the same normalized difference formula as amount similarity. | float or null |
| paymentReferenceSimilarity | Normalized similarity of the selected payments' references; missing references produce null. | float or null |
| samePaymentRun | Equality of the selected payments' trimmed run IDs; missing IDs produce null. | bool or null |
| partialPaymentRatio | Minimum of the two invoice allocation totals divided by their reviewed invoice totals, each capped at 1. | float or null |

Financial totals and currencies must be explicitly reviewed; missing, non-finite,
zero or negative reviewed totals are rejected under the existing payment
financial-validation rules. Other optional values retain the training formula's
missing-value behavior. `paymentDate` is required by allocation eligibility but
is not an input to any of the 13 formulas.

Voided allocations are excluded. Other active allocations that fail PAY-08
validation cause a clear error instead of being silently omitted. When both
selected allocations belong to the same invoice, each side receives the same
invoice-level allocation aggregate, while references and run IDs remain specific
to the selected payments. This corrects the former production mapping that
supplied only the selected allocation to invoice-level training formulas.

Both saved pipelines consume the ordered 13-column DataFrame and have a fitted
median imputer. Logistic Regression also has a fitted scaler; Random Forest
does not. Probability estimates remain preliminary and uncalibrated.
