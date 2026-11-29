# Payment creation warnings

`POST /api/invoices/{invoice_id}/payments` records a payment already made
outside the application. In addition to the existing request fields, it accepts
`confirm_overpayment` (boolean, default `false`). Amounts must fit the
`NUMERIC(14,2)` payment column without rounding.

The successful response retains `payment` and `allocation` and adds:

- `duplicate_warnings`: zero or more objects with `payment_id`, `reason`, and
  `message`. Reasons are `EXACT_PAYMENT_REFERENCE` and
  `EXACT_AMOUNT_CURRENCY_DATE`. Warnings never block creation.
- `overpayment_warning`: null or an object containing the confirmation code,
  message, and the amounts described below.
- `invoice_summary`: `invoice_total`, `existing_active_paid_amount`,
  `proposed_payment_amount`, `projected_total_paid_amount`, and
  `projected_overpaid_amount` for this operation. Decimal amounts are strings.

If the proposed total exceeds the reviewed invoice total and confirmation is
false, the endpoint responds with HTTP 409. Its `detail` object contains
`code: "OVERPAYMENT_CONFIRMATION_REQUIRED"`, `message`, the five amount fields
above, and `duplicate_warnings`. Nothing is saved. The client may retry with
the same idempotency key and `confirm_overpayment: true`; checks are rerun
against the latest active payments under the invoice lock.

A retry of a payment already saved returns the original payment and warning
snapshot from its creation audit, regardless of the confirmation flag. For
payments created before warning snapshots existed, warnings and summary are
recomputed from the current active payments, excluding the replayed payment.
Only non-voided payments of the same invoice are considered. Database writers
must acquire the same invoice lock for concurrent checks to remain effective.

## Void a payment

`POST /api/payments/{payment_id}/void` requires authentication and a JSON
body such as `{"reason": "Recorded against the wrong invoice"}`. The reason is
trimmed and must contain 1–500 characters. A successful response is the payment
object with `voidedAt`, `voidedBy`, and `voidReason` populated. A missing
payment returns 404; an already voided payment returns 409 with
`detail.code: "PAYMENT_ALREADY_VOIDED"`. The payment and allocations remain
stored. The operation updates the active invoice summary and writes a separate
`VOID` audit entry in the same transaction.

## Invoice payment summary

Authenticated `GET /api/invoices/{invoice_id}` and `GET /api/invoices/`
include `invoiceTotal`, `currency` and `paymentSummary`. The summary contains
decimal strings for `totalPaid`, `remainingAmount` and `overpaidAmount`, plus
`paymentStatus` (`unpaid`, `partially_paid`, `paid` or `overpaid`) and the
latest active actual payment date as `lastPaymentAt`.

The total and currency must be explicitly present in reviewed invoice fields.
When they are unavailable, these summary fields are null and
`paymentSummaryUnavailableReason` explains why; OCR-only values are not used.
Active payments with legacy non-null statuses produce a 409
`LEGACY_PAYMENT_RECONCILIATION_REQUIRED` instead of being silently classified.
An active payment in a different currency produces 409
`PAYMENT_CURRENCY_MISMATCH`. Review changes that would produce such a mismatch
are rejected transactionally. Payment creation and voiding update the stored
invoice totals in the same transaction as the payment and audit changes.

## Prediction eligibility

Allocation listing and direct prediction-pair validation require an existing
invoice and matching, non-voided payment with no legacy status, a valid
non-future payment date, positive amounts, and an allocation amount no greater
than the payment amount. The explicitly reviewed invoice currency must match
the payment currency. A pair must contain two distinct eligible allocations;
invoice payment status does not disqualify partial or overpaid payments.
Allocation history remains accessible independently of prediction eligibility.
