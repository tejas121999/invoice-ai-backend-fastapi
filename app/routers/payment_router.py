from fastapi import APIRouter, Depends, status
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.security import get_current_user
from app.models.user import User
from app.schemas.payment_schema import (
    PaymentCreateRequest,
    PaymentResponse,
    PaymentStatusUpdateRequest,
)
from app.services.payment_service import (
    create_payment_attempt,
    get_payment_service,
    list_invoice_payments_service,
    update_payment_status,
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
    response_model=PaymentResponse,
    status_code=status.HTTP_201_CREATED,
)
def create_invoice_payment(
    invoice_id: int,
    payload: PaymentCreateRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    return create_payment_attempt(
        db,
        invoice_id=invoice_id,
        amount=payload.amount,
        currency=payload.currency,
        idempotency_key=payload.idempotency_key,
        authenticated_user_id=current_user.id,
        payment_reference=payload.payment_reference,
    )


@router.patch(
    "/api/payments/{payment_id}/status",
    response_model=PaymentResponse,
)
def update_invoice_payment_status(
    payment_id: int,
    payload: PaymentStatusUpdateRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    return update_payment_status(
        db,
        payment_id,
        payload.status,
        authenticated_user_id=current_user.id,
        payment_reference=payload.payment_reference,
        failure_reason=payload.failure_reason,
    )
