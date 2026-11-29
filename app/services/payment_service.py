from datetime import date, datetime, timezone
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation

from fastapi import HTTPException
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from sqlalchemy.orm import Session
from starlette import status

from app.repositories.invoice_repository import (
    get_extracted_invoice_data_by_invoice_id,
    get_invoice_by_id,
)
from app.repositories.audit_repository import get_payment_creation_audit
from app.repositories.payment_allocation_repository import (
    create_payment_allocation,
)
from app.repositories.payment_repository import (
    create_payment_record,
    find_payment_by_idempotency_key,
    get_invoice_for_update,
    get_active_invoice_payments,
    get_invoice_payment_attempts,
    get_payment_by_id,
    get_payment_for_update,
    get_payment_invoice_id,
)
from app.models.payment import Payment
from app.models.invoice import Invoice
from app.schemas.payment_schema import (
    DuplicatePaymentWarning,
    OverpaymentConfirmationDetail,
    OverpaymentWarning,
    PaymentOperationSummary,
)
from app.services.audit_service import save_audit_log


def get_payment_service(db: Session, payment_id: int) -> Payment:
    payment = get_payment_by_id(db, payment_id)
    if payment is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Payment not found.",
        )
    return payment


def list_invoice_payments_service(db: Session, invoice_id: int) -> list[Payment]:
    if get_invoice_by_id(db, invoice_id) is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Invoice not found.",
        )
    return get_invoice_payment_attempts(db, invoice_id)


def _payment_validation_error(detail: str) -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_400_BAD_REQUEST,
        detail=detail,
    )


def _normalize_currency(currency: str | None) -> str | None:
    if not isinstance(currency, str):
        return None
    normalized = currency.strip().upper()
    return normalized or None


def _reviewed_field(extraction, field: str):
    for attribute in ("reviewedFieldsJson", "reviewedData"):
        values = getattr(extraction, attribute, None)
        if isinstance(values, dict):
            value = values.get(field)
            if value is not None and not (
                isinstance(value, str) and not value.strip()
            ):
                return value
    return None


def _checked_active_payments(db: Session, invoice_id: int, currency: str | None = None) -> list[Payment]:
    payments = get_active_invoice_payments(db, invoice_id)
    if any(payment.status is not None for payment in payments):
        raise HTTPException(
            status_code=409,
            detail={"code": "LEGACY_PAYMENT_RECONCILIATION_REQUIRED",
                    "message": "Active legacy-status payments require reconciliation."},
        )
    if currency is not None and any(_normalize_currency(payment.currency) != currency for payment in payments):
        raise HTTPException(
            status_code=409,
            detail={"code": "PAYMENT_CURRENCY_MISMATCH",
                    "message": "Active payment currency does not match the reviewed invoice currency."},
        )
    return payments


@dataclass(frozen=True)
class InvoicePaymentSummary:
    invoice_total: Decimal
    currency: str
    total_paid: Decimal
    remaining_amount: Decimal
    overpaid_amount: Decimal
    payment_status: str
    last_payment_date: date | None


def calculate_invoice_payment_summary(
    db: Session, invoice: Invoice,
) -> InvoicePaymentSummary:
    _, currency, total = _reviewed_invoice_financials(db, invoice.id, invoice=invoice)
    payments = _checked_active_payments(db, invoice.id, currency)
    paid = sum((payment.amount for payment in payments), Decimal("0.00"))
    if paid == 0:
        payment_status = "unpaid"
    elif paid < total:
        payment_status = "partially_paid"
    elif paid == total:
        payment_status = "paid"
    else:
        payment_status = "overpaid"
    dates = [payment.paymentDate for payment in payments if payment.paymentDate is not None]
    return InvoicePaymentSummary(
        invoice_total=total, currency=currency, total_paid=paid,
        remaining_amount=max(total - paid, Decimal("0.00")),
        overpaid_amount=max(paid - total, Decimal("0.00")),
        payment_status=payment_status, last_payment_date=max(dates) if dates else None,
    )


def _reviewed_invoice_financials(
    db: Session,
    invoice_id: int,
    *,
    invoice=None,
) -> tuple[object, str, Decimal]:
    invoice = invoice or get_invoice_by_id(db, invoice_id)
    if invoice is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Invoice not found.",
        )

    extraction = get_extracted_invoice_data_by_invoice_id(db, invoice_id)
    if extraction is None or not extraction.isReviewed:
        raise _payment_validation_error(
            "Invoice financial information must be reviewed before payment tracking."
        )

    invoice_currency = _normalize_currency(_reviewed_field(extraction, "currency"))
    if invoice_currency is None:
        raise _payment_validation_error(
            "Reviewed invoice currency is required for payment tracking."
        )
    try:
        invoice_total = Decimal(str(_reviewed_field(extraction, "totalAmount")))
    except (InvalidOperation, TypeError, ValueError) as exc:
        raise _payment_validation_error(
            "Reviewed invoice total is required for payment tracking."
        ) from exc
    if not invoice_total.is_finite() or invoice_total <= Decimal("0"):
        raise _payment_validation_error(
            "Reviewed invoice total must be positive for payment tracking."
        )
    return invoice, invoice_currency, invoice_total


def _positive_decimal(value: Decimal | str | int | float) -> Decimal:
    try:
        amount = value if isinstance(value, Decimal) else Decimal(str(value))
    except (InvalidOperation, TypeError, ValueError) as exc:
        raise _payment_validation_error(
            "Payment amount must be a valid positive decimal."
        ) from exc
    if not amount.is_finite() or amount <= Decimal("0"):
        raise _payment_validation_error(
            "Payment amount must be greater than zero."
        )
    try:
        if amount > Decimal("999999999999.99") or amount != amount.quantize(Decimal("0.01")):
            raise _payment_validation_error(
                "Payment amount must fit the currency precision of two decimal places."
            )
    except InvalidOperation as exc:
        raise _payment_validation_error("Payment amount exceeds the supported precision.") from exc
    return amount


def _same_create_request(
    payment: Payment,
    invoice_id: int,
    amount: Decimal,
    currency: str,
    authenticated_user_id: int,
    payment_date: date,
    payment_reference: str | None,
) -> bool:
    return (
        payment.invoiceId == invoice_id
        and payment.amount == amount
        and _normalize_currency(payment.currency) == currency
        and payment.createdBy == authenticated_user_id
        and payment.paymentDate == payment_date
        and payment.paymentReference == payment_reference
    )


def _payment_date_value(value: date | str | None) -> date:
    if isinstance(value, datetime):
        value = value.date()
    if isinstance(value, str):
        try:
            value = date.fromisoformat(value)
        except ValueError as exc:
            raise _payment_validation_error(
                "Payment date must be a valid ISO date."
            ) from exc
    if not isinstance(value, date):
        raise _payment_validation_error("Payment date is required.")
    if value > date.today():
        raise _payment_validation_error("Payment date cannot be in the future.")
    return value


@dataclass(frozen=True)
class PaymentCreationResult:
    payment: Payment
    duplicate_warnings: list[DuplicatePaymentWarning]
    overpayment_warning: OverpaymentWarning | None
    invoice_summary: PaymentOperationSummary


def _duplicate_warnings(
    payments: list[Payment],
    *,
    amount: Decimal,
    currency: str,
    payment_date: date | None,
    reference: str | None,
) -> list[DuplicatePaymentWarning]:
    normalized_reference = reference.strip().casefold() if reference else ""
    warnings: list[DuplicatePaymentWarning] = []
    for payment in payments:
        if _normalize_currency(payment.currency) != currency:
            continue
        existing_reference = (
            payment.paymentReference.strip().casefold()
            if payment.paymentReference else ""
        )
        if normalized_reference and existing_reference == normalized_reference:
            warnings.append(DuplicatePaymentWarning(
                payment_id=payment.id,
                reason="EXACT_PAYMENT_REFERENCE",
                message="An active payment has the same payment reference.",
            ))
        if payment_date is not None and payment.amount == amount and payment.paymentDate == payment_date:
            warnings.append(DuplicatePaymentWarning(
                payment_id=payment.id,
                reason="EXACT_AMOUNT_CURRENCY_DATE",
                message="An active payment has the same amount, currency and payment date.",
            ))
    return warnings


def _operation_warnings(
    payments: list[Payment], invoice_total: Decimal, amount: Decimal,
    currency: str, payment_date: date | None, reference: str | None,
) -> tuple[list[DuplicatePaymentWarning], OverpaymentWarning | None, PaymentOperationSummary]:
    existing_total = sum((p.amount for p in payments), Decimal("0"))
    projected = existing_total + amount
    summary = PaymentOperationSummary(
        invoice_total=invoice_total,
        existing_active_paid_amount=existing_total,
        proposed_payment_amount=amount,
        projected_total_paid_amount=projected,
        projected_overpaid_amount=max(projected - invoice_total, Decimal("0")),
    )
    overpayment = (
        OverpaymentWarning(**summary.model_dump()) if projected > invoice_total else None
    )
    return _duplicate_warnings(
        payments, amount=amount, currency=currency,
        payment_date=payment_date, reference=reference,
    ), overpayment, summary


def _replay_result(
    db: Session, payment: Payment, invoice_total: Decimal | None = None,
) -> PaymentCreationResult:
    audit = get_payment_creation_audit(db, payment.id)
    if audit is not None and isinstance(audit.newData, dict):
        snapshot = audit.newData.get("paymentOperation")
        if snapshot is not None:
            return PaymentCreationResult(
                payment=payment,
                duplicate_warnings=[
                    DuplicatePaymentWarning.model_validate(warning)
                    for warning in snapshot["duplicate_warnings"]
                ],
                overpayment_warning=(
                    OverpaymentWarning.model_validate(snapshot["overpayment_warning"])
                    if snapshot["overpayment_warning"] is not None else None
                ),
                invoice_summary=PaymentOperationSummary.model_validate(snapshot["invoice_summary"]),
            )
    if invoice_total is None:
        _, _, invoice_total = _reviewed_invoice_financials(db, payment.invoiceId)
    payments = [
        item for item in get_active_invoice_payments(db, payment.invoiceId)
        if item.id != payment.id
    ]
    warnings, overpayment, summary = _operation_warnings(
        payments, invoice_total, payment.amount, payment.currency,
        payment.paymentDate, payment.paymentReference,
    )
    return PaymentCreationResult(payment, warnings, overpayment, summary)


def record_payment(
    db: Session,
    *,
    invoice_id: int,
    amount: Decimal | str | int | float,
    currency: str,
    payment_date: date | str | None,
    idempotency_key: str,
    authenticated_user_id: int,
    payment_reference: str | None = None,
    confirm_overpayment: bool = False,
) -> PaymentCreationResult:
    normalized_key = idempotency_key.strip() if isinstance(idempotency_key, str) else ""
    if not normalized_key:
        raise _payment_validation_error("Idempotency key is required.")
    payment_currency = _normalize_currency(currency)
    if payment_currency is None:
        raise _payment_validation_error("Payment currency is required.")
    normalized_amount = _positive_decimal(amount)
    normalized_payment_date = _payment_date_value(payment_date)
    if not isinstance(confirm_overpayment, bool):
        raise _payment_validation_error("Overpayment confirmation must be a boolean.")

    invoice_total = None
    try:
        invoice = get_invoice_for_update(db, invoice_id)
        if invoice is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND, detail="Invoice not found."
            )
        _checked_active_payments(db, invoice_id)
        existing = find_payment_by_idempotency_key(db, normalized_key)
        if existing is not None:
            if not _same_create_request(
                existing, invoice_id, normalized_amount, payment_currency,
                authenticated_user_id, normalized_payment_date, payment_reference,
            ):
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail="Idempotency key is already used by another payment request.",
                )
            result = _replay_result(db, existing)
            db.rollback()
            return result

        invoice, invoice_currency, invoice_total = _reviewed_invoice_financials(
            db, invoice_id, invoice=invoice,
        )
        if payment_currency != invoice_currency:
            raise _payment_validation_error(
                "Payment currency must match the reviewed invoice currency."
            )
        active_payments = _checked_active_payments(db, invoice_id, invoice_currency)
        duplicate_warnings, overpayment_warning, summary = _operation_warnings(
            active_payments, invoice_total, normalized_amount, payment_currency,
            normalized_payment_date, payment_reference,
        )
        if overpayment_warning is not None and not confirm_overpayment:
            detail = OverpaymentConfirmationDetail(
                **overpayment_warning.model_dump(),
                duplicate_warnings=duplicate_warnings,
            )
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=detail.model_dump(mode="json"),
            )
        payment = create_payment_record(
            db,
            invoice_id=invoice_id,
            amount=normalized_amount,
            currency=payment_currency,
            idempotency_key=normalized_key,
            created_by=authenticated_user_id,
            payment_date=normalized_payment_date,
            payment_reference=payment_reference,
        )
        create_payment_allocation(
            db,
            payment_id=payment.id,
            invoice_id=invoice_id,
            allocated_amount=normalized_amount,
        )
        _recalculate_invoice_payment_summary(db, invoice)
        save_audit_log(
            db=db,
            entity="Payment",
            entity_id=payment.id,
            action="CREATE",
            user_id=authenticated_user_id,
            old_data={},
            new_data={
                "invoiceId": payment.invoiceId,
                "amount": str(payment.amount),
                "currency": payment.currency,
                "paymentDate": payment.paymentDate.isoformat(),
                "paymentReference": payment.paymentReference,
                "createdBy": payment.createdBy,
                "paymentOperation": {
                    "confirmed_overpayment": bool(overpayment_warning and confirm_overpayment),
                    "duplicate_warnings": [
                        warning.model_dump(mode="json") for warning in duplicate_warnings
                    ],
                    "overpayment_warning": (
                        overpayment_warning.model_dump(mode="json")
                        if overpayment_warning else None
                    ),
                    "invoice_summary": summary.model_dump(mode="json"),
                },
            },
        )
        db.flush()
        db.commit()
        db.refresh(payment)
        return PaymentCreationResult(payment, duplicate_warnings, overpayment_warning, summary)
    except IntegrityError as exc:
        db.rollback()
        existing = find_payment_by_idempotency_key(db, normalized_key)
        if invoice_total is not None and existing is not None and _same_create_request(
            existing,
            invoice_id,
            normalized_amount,
            payment_currency,
            authenticated_user_id,
            normalized_payment_date,
            payment_reference,
        ):
            return _replay_result(db, existing, invoice_total)
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Payment request conflicts with an existing record.",
        ) from exc
    except HTTPException:
        db.rollback()
        raise
    except SQLAlchemyError:
        db.rollback()
        raise
    except Exception:
        db.rollback()
        raise


def create_payment(
    db: Session, *, invoice_id: int, amount: Decimal | str | int | float,
    currency: str, payment_date: date | str | None, idempotency_key: str,
    authenticated_user_id: int, payment_reference: str | None = None,
    confirm_overpayment: bool = False,
) -> Payment:
    return record_payment(
        db, invoice_id=invoice_id, amount=amount, currency=currency,
        payment_date=payment_date, idempotency_key=idempotency_key,
        authenticated_user_id=authenticated_user_id, payment_reference=payment_reference,
        confirm_overpayment=confirm_overpayment,
    ).payment


def void_payment(
    db: Session, payment_id: int, *, reason: str, authenticated_user_id: int,
) -> Payment:
    if not isinstance(reason, str) or not reason.strip() or len(reason.strip()) > 500:
        raise _payment_validation_error("Void reason must contain 1 to 500 characters.")
    reason = reason.strip()
    try:
        invoice_id = get_payment_invoice_id(db, payment_id)
        if invoice_id is None:
            raise HTTPException(status_code=404, detail="Payment not found.")
        invoice = get_invoice_for_update(db, invoice_id)
        if invoice is None:
            raise HTTPException(status_code=404, detail="Invoice not found.")
        _checked_active_payments(db, invoice_id)
        payment = get_payment_for_update(db, payment_id)
        if payment is None or payment.invoiceId != invoice_id:
            raise HTTPException(status_code=404, detail="Payment not found.")
        if payment.voidedAt is not None:
            raise HTTPException(
                status_code=409,
                detail={"code": "PAYMENT_ALREADY_VOIDED", "message": "Payment has already been voided."},
            )
        old_data = {
            "invoiceId": payment.invoiceId,
            "amount": str(payment.amount),
            "currency": payment.currency,
            "paymentDate": payment.paymentDate.isoformat() if payment.paymentDate else None,
            "paymentReference": payment.paymentReference,
            "createdBy": payment.createdBy,
            "voidedAt": None,
            "voidedBy": None,
            "voidReason": None,
        }
        voided_at = datetime.now(timezone.utc).replace(tzinfo=None)
        payment.voidedAt = voided_at
        payment.voidedBy = authenticated_user_id
        payment.voidReason = reason
        payment.updatedAt = voided_at
        db.flush()
        _recalculate_invoice_payment_summary(db, invoice)
        save_audit_log(
            db=db,
            entity="Payment",
            entity_id=payment.id,
            action="VOID",
            user_id=authenticated_user_id,
            old_data=old_data,
            new_data={
                **old_data,
                "voidedAt": voided_at.isoformat(),
                "voidedBy": authenticated_user_id,
                "voidReason": reason,
            },
        )
        db.flush()
        db.commit()
        db.refresh(payment)
        return payment
    except Exception:
        db.rollback()
        raise


def _recalculate_invoice_payment_summary(
    db: Session,
    invoice: Invoice,
) -> None:
    payments = _checked_active_payments(db, invoice.id)
    try:
        summary = calculate_invoice_payment_summary(db, invoice)
    except HTTPException as exc:
        if exc.status_code != 400 or payments:
            raise
        summary = None
    invoice.paidAmount = summary.total_paid if summary else Decimal("0.00")
    invoice.paymentStatus = summary.payment_status if summary else "unpaid"
    latest_payment_date = summary.last_payment_date if summary else None
    invoice.lastPaymentAt = (
        datetime.combine(latest_payment_date, datetime.min.time())
        if latest_payment_date is not None else None
    )
    invoice.updatedAt = datetime.utcnow()
    db.add(invoice)
    db.flush()
