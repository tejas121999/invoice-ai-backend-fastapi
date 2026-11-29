from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from typing import Any

from fastapi import HTTPException
from sqlalchemy.orm import Session
from starlette import status

from app.models.payment import Payment
from app.models.payment_allocation import PaymentAllocation
from app.repositories.payment_allocation_repository import (
    get_allocations_by_invoice_id,
    get_allocations_by_payment_id,
    get_invoice_extractions_by_ids,
    get_payment_allocation_by_id,
    get_payment_allocation_details,
    get_payment_allocation_pair_details,
    get_active_payment_allocations,
)
from app.services.payment_service import _reviewed_field


def _normalize_currency(currency: Any) -> str | None:
    if not isinstance(currency, str):
        return None
    normalized = currency.strip().upper()
    return normalized or None


def _finite_decimal(value: Any) -> Decimal | None:
    try:
        amount = value if isinstance(value, Decimal) else Decimal(str(value))
    except (InvalidOperation, TypeError, ValueError):
        return None
    return amount if amount.is_finite() else None


def is_payment_active(payment: Payment | None) -> bool:
    return payment is not None and payment.voidedAt is None and payment.status is None


def _reviewed_invoice_currencies(db: Session, invoice_ids: list[int]) -> dict[int, str | None]:
    extractions = get_invoice_extractions_by_ids(db, invoice_ids)
    return {
        invoice_id: _normalize_currency(_reviewed_field(extraction, "currency"))
        if extraction.isReviewed else None
        for invoice_id, extraction in extractions.items()
    }


def _not_found_validation(allocation_id: int | None) -> dict[str, Any]:
    return {
        "allocation_id": allocation_id,
        "exists": False,
        "invoice_valid": False,
        "payment_valid": False,
        "amount_valid": False,
        "currency_valid": False,
        "payment_active": False,
        "eligible": False,
        "errors": ["Payment allocation not found."],
        "allocation": None,
    }


def validate_payment_allocation(
    allocation: PaymentAllocation | None,
    *,
    allocation_id: int | None = None,
    invoice_currency: str | None = None,
) -> dict[str, Any]:
    resolved_id = allocation_id if allocation_id is not None else getattr(allocation, "id", None)
    if allocation is None:
        return _not_found_validation(resolved_id)

    errors: list[str] = []
    invoice = allocation.invoice
    payment = allocation.payment

    invoice_valid = (
        invoice is not None
        and invoice.id == allocation.invoiceId
    )
    if not invoice_valid:
        errors.append("Allocation is not associated with a valid invoice.")

    payment_valid = (
        payment is not None
        and payment.id == allocation.paymentId
    )
    if not payment_valid:
        errors.append("Allocation is not associated with a valid payment.")

    relationship_valid = True
    if payment is not None and allocation.invoiceId != payment.invoiceId:
        relationship_valid = False
        errors.append(
            "Allocation invoiceId must match the associated payment invoiceId."
        )
    if payment is not None:
        if payment.invoice is None or payment.invoice.id != payment.invoiceId:
            relationship_valid = False
            errors.append(
                "Associated payment invoice relationship is inconsistent."
            )

    allocated_amount = _finite_decimal(allocation.allocatedAmount)
    payment_amount = _finite_decimal(payment.amount) if payment is not None else None
    amount_valid = (
        allocated_amount is not None
        and allocated_amount > Decimal("0")
        and payment_amount is not None
        and payment_amount > Decimal("0")
        and allocated_amount <= payment_amount
    )
    if allocated_amount is None or allocated_amount <= Decimal("0"):
        errors.append("Allocated amount must be greater than zero.")
    elif payment_amount is None or payment_amount <= Decimal("0"):
        errors.append("Associated payment amount must be a valid positive amount.")
    elif allocated_amount > payment_amount:
        errors.append("Allocated amount cannot exceed the associated payment amount.")

    payment_currency = _normalize_currency(
        payment.currency if payment is not None else None
    )
    normalized_invoice_currency = _normalize_currency(invoice_currency)
    currency_valid = payment_currency is not None and normalized_invoice_currency is not None
    if payment_currency is None:
        errors.append("Associated payment currency is required.")
    if normalized_invoice_currency is None:
        errors.append("Reviewed invoice currency is required.")
    elif payment_currency is not None and normalized_invoice_currency != payment_currency:
        currency_valid = False
        errors.append(
            "Payment currency must match the associated invoice currency."
        )

    payment_active = is_payment_active(payment)
    if payment is not None and not payment_active:
        errors.append(
            "Only allocations associated with active payments are eligible."
        )
    payment_date = payment.paymentDate if payment is not None else None
    date_valid = (
        isinstance(payment_date, date)
        and not isinstance(payment_date, datetime)
        and payment_date <= date.today()
    )
    if not date_valid:
        errors.append("Associated payment date must be a valid non-future date.")

    eligible = (
        invoice_valid
        and payment_valid
        and relationship_valid
        and amount_valid
        and currency_valid
        and payment_active
        and date_valid
    )
    return {
        "allocation_id": allocation.id,
        "exists": True,
        "invoice_valid": invoice_valid and relationship_valid,
        "payment_valid": payment_valid,
        "amount_valid": amount_valid,
        "currency_valid": currency_valid,
        "payment_active": payment_active,
        "eligible": eligible,
        "errors": errors,
        "allocation": allocation,
    }


def get_payment_allocation_service(
    db: Session,
    allocation_id: int,
) -> PaymentAllocation:
    allocation = get_payment_allocation_by_id(db, allocation_id)
    if allocation is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Payment allocation not found.",
        )
    return allocation


def list_invoice_allocations_service(
    db: Session,
    invoice_id: int,
) -> list[PaymentAllocation]:
    return get_allocations_by_invoice_id(db, invoice_id)


def list_payment_allocations_service(
    db: Session,
    payment_id: int,
) -> list[PaymentAllocation]:
    return get_allocations_by_payment_id(db, payment_id)


def list_eligible_allocations_service(db: Session) -> list[PaymentAllocation]:
    allocations = get_active_payment_allocations(db)
    currencies = _reviewed_invoice_currencies(
        db,
        [allocation.invoiceId for allocation in allocations],
    )
    return [
        allocation
        for allocation in allocations
        if validate_payment_allocation(
            allocation,
            invoice_currency=currencies.get(allocation.invoiceId),
        )["eligible"]
    ]


def get_payment_allocation_details_service(
    db: Session,
    allocation_id: int,
) -> PaymentAllocation:
    allocation = get_payment_allocation_details(db, allocation_id)
    if allocation is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Payment allocation not found.",
        )
    return allocation


def get_validated_payment_allocation_pair(
    db: Session,
    first_allocation_id: int,
    second_allocation_id: int,
) -> dict[str, Any]:
    """Prepare two validated allocation records without making a prediction.

    Reviewed invoice currency is required; missing values are not inferred.
    """
    records = get_payment_allocation_pair_details(
        db,
        first_allocation_id,
        second_allocation_id,
    )
    by_id = {record.id: record for record in records}
    invoice_ids = [record.invoiceId for record in records]
    invoice_currencies = _reviewed_invoice_currencies(db, invoice_ids)

    first = by_id.get(first_allocation_id)
    second = by_id.get(second_allocation_id)
    validations = [
        validate_payment_allocation(
            first,
            allocation_id=first_allocation_id,
            invoice_currency=(
                invoice_currencies.get(first.invoiceId) if first is not None else None
            ),
        ),
        validate_payment_allocation(
            second,
            allocation_id=second_allocation_id,
            invoice_currency=(
                invoice_currencies.get(second.invoiceId) if second is not None else None
            ),
        ),
    ]
    missing_ids = [
        validation["allocation_id"]
        for validation in validations
        if not validation["exists"]
    ]
    errors = [
        {
            "allocation_id": validation["allocation_id"],
            "message": message,
        }
        for validation in validations
        for message in validation["errors"]
    ]
    distinct = first_allocation_id != second_allocation_id
    if not distinct:
        errors.append({
            "allocation_id": first_allocation_id,
            "message": "Allocation IDs must be different.",
        })
    eligible = len(validations) == 2 and all(
        validation["eligible"] for validation in validations
    ) and distinct
    return {
        "found": not missing_ids,
        "eligible": eligible,
        "allocation_ids": [first_allocation_id, second_allocation_id],
        "missing_allocation_ids": missing_ids,
        "first_allocation": first,
        "second_allocation": second,
        "allocations": [first, second],
        "validations": validations,
        "errors": errors,
    }


def get_allocation_pair_service(
    db: Session,
    first_allocation_id: int,
    second_allocation_id: int,
) -> dict[str, Any]:
    return get_validated_payment_allocation_pair(
        db,
        first_allocation_id,
        second_allocation_id,
    )


get_allocation_by_id_service = get_payment_allocation_service
get_allocation_details_service = get_payment_allocation_details_service
retrieve_allocation_pair_service = get_allocation_pair_service
