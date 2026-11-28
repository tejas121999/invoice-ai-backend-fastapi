from sqlalchemy.orm import Session, joinedload

from app.models.extracted_invoice import ExtractedInvoiceData
from app.models.payment import Payment
from app.models.payment_allocation import PaymentAllocation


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


def get_successful_payment_allocations(
    db: Session,
) -> list[PaymentAllocation]:
    """Return allocations whose associated payment currently settled successfully."""
    with db.no_autoflush:
        return (
            db.query(PaymentAllocation)
            .join(Payment, PaymentAllocation.paymentId == Payment.id)
            .options(
                joinedload(PaymentAllocation.invoice),
                joinedload(PaymentAllocation.payment).joinedload(Payment.invoice),
            )
            .filter(
                Payment.status == "successful",
                PaymentAllocation.allocatedAmount > 0,
                PaymentAllocation.allocatedAmount <= Payment.amount,
            )
            .order_by(PaymentAllocation.id)
            .all()
        )


def get_invoice_currencies_by_ids(
    db: Session,
    invoice_ids: list[int],
) -> dict[int, str | None]:
    """Load available extracted invoice currencies without per-allocation queries."""
    unique_ids = sorted(set(invoice_ids))
    if not unique_ids:
        return {}

    with db.no_autoflush:
        rows = (
            db.query(ExtractedInvoiceData.invoiceId, ExtractedInvoiceData.currency)
            .filter(ExtractedInvoiceData.invoiceId.in_(unique_ids))
            .order_by(ExtractedInvoiceData.id)
            .all()
        )
    currencies: dict[int, str | None] = {}
    for invoice_id, currency in rows:
        currencies.setdefault(invoice_id, currency)
    return currencies


get_allocation_by_id = get_payment_allocation_by_id
get_allocation_details = get_payment_allocation_details
get_eligible_allocations = get_successful_payment_allocations
