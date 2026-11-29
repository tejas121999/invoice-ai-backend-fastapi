from fastapi import APIRouter, Depends, status
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.security import get_current_user
from app.models.user import User
from app.schemas.payment_schema import (
    PaymentCreateRequest,
    PaymentCreateResponse,
    PaymentConflictResponse,
    PaymentResponse,
    PaymentVoidRequest,
)
from app.services.payment_service import (
    record_payment,
    get_payment_service,
    list_invoice_payments_service,
    void_payment,
)


router = APIRouter(tags=["Payments"])


@router.get("/api/payments/{payment_id}", response_model=PaymentResponse)
def get_payment(
    payment_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    return get_payment_service(db, payment_id)


@router.get(
    "/api/invoices/{invoice_id}/payments",
    response_model=list[PaymentResponse],
)
def list_invoice_payments(
    invoice_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    return list_invoice_payments_service(db, invoice_id)


@router.post(
    "/api/invoices/{invoice_id}/payments",
    response_model=PaymentCreateResponse,
    status_code=status.HTTP_201_CREATED,
    responses={
        409: {
            "model": PaymentConflictResponse,
            "description": "Overpayment confirmation required or idempotency conflict",
        }
    },
)
def create_invoice_payment(
    invoice_id: int,
    payload: PaymentCreateRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    result = record_payment(
        db,
        invoice_id=invoice_id,
        amount=payload.amount,
        currency=payload.currency,
        payment_date=payload.payment_date,
        idempotency_key=payload.idempotency_key,
        authenticated_user_id=current_user.id,
        payment_reference=payload.payment_reference,
        confirm_overpayment=payload.confirm_overpayment,
    )
    return {
        "payment": result.payment,
        "allocation": result.payment.allocations[0],
        "duplicate_warnings": result.duplicate_warnings,
        "overpayment_warning": result.overpayment_warning,
        "invoice_summary": result.invoice_summary,
    }


@router.post("/api/payments/{payment_id}/void", response_model=PaymentResponse)
def void_invoice_payment(
    payment_id: int,
    payload: PaymentVoidRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    return void_payment(
        db, payment_id, reason=payload.reason, authenticated_user_id=current_user.id
    )
