from decimal import Decimal

from sqlalchemy import func
from sqlalchemy.orm import Session, joinedload

from app.models.extracted_invoice import ExtractedInvoiceData
from app.models.payment import Payment
from app.models.payment_allocation import PaymentAllocation


def create_payment_allocation(
    db: Session,
    *,
    payment_id: int,
    invoice_id: int,
    allocated_amount: Decimal,
) -> PaymentAllocation:
    allocation = PaymentAllocation(
        paymentId=payment_id,
        invoiceId=invoice_id,
        allocatedAmount=allocated_amount,
    )
    db.add(allocation)
    db.flush()
    return allocation


def get_payment_allocation_by_id(
    db: Session,
    allocation_id: int,
) -> PaymentAllocation | None:
    with db.no_autoflush:
        return (
            db.query(PaymentAllocation)
            .filter(PaymentAllocation.id == allocation_id)
            .first()
        )


def get_allocations_by_invoice_id(
    db: Session,
    invoice_id: int,
) -> list[PaymentAllocation]:
    with db.no_autoflush:
        return (
            db.query(PaymentAllocation)
            .filter(PaymentAllocation.invoiceId == invoice_id)
            .order_by(PaymentAllocation.createdAt, PaymentAllocation.id)
            .all()
        )


def get_allocations_by_payment_id(
    db: Session,
    payment_id: int,
) -> list[PaymentAllocation]:
    with db.no_autoflush:
        return (
            db.query(PaymentAllocation)
            .filter(PaymentAllocation.paymentId == payment_id)
            .order_by(PaymentAllocation.createdAt, PaymentAllocation.id)
            .all()
        )


def get_payment_allocation_details(
    db: Session,
    allocation_id: int,
) -> PaymentAllocation | None:
    """Return an allocation with its invoice and payment in one query."""
    with db.no_autoflush:
        return (
            db.query(PaymentAllocation)
            .options(
                joinedload(PaymentAllocation.invoice),
                joinedload(PaymentAllocation.payment).joinedload(Payment.invoice),
            )
            .filter(PaymentAllocation.id == allocation_id)
            .first()
        )


def get_payment_allocation_pair_details(
    db: Session,
    first_allocation_id: int,
    second_allocation_id: int,
) -> list[PaymentAllocation]:
    """Retrieve requested allocation records and eagerly load their relations."""
    if first_allocation_id == second_allocation_id:
        requested_ids = [first_allocation_id]
    else:
        requested_ids = [first_allocation_id, second_allocation_id]

    with db.no_autoflush:
        return (
            db.query(PaymentAllocation)
            .options(
                joinedload(PaymentAllocation.invoice),
                joinedload(PaymentAllocation.payment).joinedload(Payment.invoice),
            )
            .filter(PaymentAllocation.id.in_(requested_ids))
            .all()
        )


def get_active_payment_allocations(
    db: Session,
) -> list[PaymentAllocation]:
    """Return allocation candidates belonging to non-voided payments."""
    with db.no_autoflush:
        return (
            db.query(PaymentAllocation)
            .join(Payment, PaymentAllocation.paymentId == Payment.id)
            .options(
                joinedload(PaymentAllocation.invoice),
                joinedload(PaymentAllocation.payment).joinedload(Payment.invoice),
            )
            .filter(
                Payment.voidedAt.is_(None),
                PaymentAllocation.allocatedAmount > 0,
                PaymentAllocation.allocatedAmount <= Payment.amount,
            )
            .order_by(PaymentAllocation.id)
            .all()
        )


def get_payment_allocations_page(
    db: Session, *, after_id: int | None, limit: int,
) -> list[PaymentAllocation]:
    with db.no_autoflush:
        query = db.query(PaymentAllocation).options(
            joinedload(PaymentAllocation.invoice),
            joinedload(PaymentAllocation.payment).joinedload(Payment.invoice),
        )
        if after_id is not None:
            query = query.filter(PaymentAllocation.id > after_id)
        return query.order_by(PaymentAllocation.id).limit(limit).all()


def get_first_invoice_extractions_by_ids(
    db: Session, invoice_ids: list[int],
) -> dict[int, ExtractedInvoiceData]:
    if not invoice_ids:
        return {}
    with db.no_autoflush:
        first_ids = (
            db.query(func.min(ExtractedInvoiceData.id).label("id"))
            .filter(ExtractedInvoiceData.invoiceId.in_(set(invoice_ids)))
            .group_by(ExtractedInvoiceData.invoiceId)
            .subquery()
        )
        rows = (
            db.query(ExtractedInvoiceData)
            .join(first_ids, ExtractedInvoiceData.id == first_ids.c.id)
            .all()
        )
    return {row.invoiceId: row for row in rows}


def get_invoice_extractions_by_ids(
    db: Session,
    invoice_ids: list[int],
) -> dict[int, ExtractedInvoiceData]:
    """Load invoice extractions without per-allocation queries."""
    unique_ids = sorted(set(invoice_ids))
    if not unique_ids:
        return {}

    with db.no_autoflush:
        rows = (
            db.query(ExtractedInvoiceData)
            .filter(ExtractedInvoiceData.invoiceId.in_(unique_ids))
            .order_by(ExtractedInvoiceData.id)
            .all()
        )
    extractions: dict[int, ExtractedInvoiceData] = {}
    for extraction in rows:
        extractions.setdefault(extraction.invoiceId, extraction)
    return extractions


get_allocation_by_id = get_payment_allocation_by_id
get_allocation_details = get_payment_allocation_details
get_eligible_allocations = get_active_payment_allocations
