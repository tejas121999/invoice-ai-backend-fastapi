from datetime import date, datetime
from decimal import Decimal

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, StrictBool, field_validator


class PaymentCreateRequest(BaseModel):
    amount: Decimal = Field(gt=0)
    currency: str = Field(min_length=1, max_length=8)
    idempotency_key: str = Field(min_length=1, max_length=100)
    payment_date: date
    payment_reference: str | None = Field(default=None, max_length=128)
    confirm_overpayment: StrictBool = False


class PaymentVoidRequest(BaseModel):
    reason: str = Field(min_length=1, max_length=500)

    @field_validator("reason", mode="before")
    @classmethod
    def trim_reason(cls, value):
        return value.strip() if isinstance(value, str) else value


class PaymentResponse(BaseModel):
    id: int
    invoiceId: int
    amount: Decimal
    currency: str
    idempotencyKey: str
    paymentReference: str | None
    createdBy: int
    paymentDate: date | None
    voidedAt: datetime | None
    voidedBy: int | None
    voidReason: str | None
    createdAt: datetime
    updatedAt: datetime

    model_config = ConfigDict(from_attributes=True)


class PaymentAllocationResponse(BaseModel):
    id: int
    paymentId: int
    invoiceId: int
    allocatedAmount: Decimal
    createdAt: datetime
    updatedAt: datetime

    model_config = ConfigDict(from_attributes=True)


class RecordedPaymentResponse(BaseModel):
    id: int
    invoiceId: int
    amount: Decimal
    currency: str
    paymentDate: date
    paymentReference: str | None
    createdBy: int
    voidedAt: datetime | None
    voidedBy: int | None
    voidReason: str | None
    createdAt: datetime
    updatedAt: datetime

    model_config = ConfigDict(from_attributes=True)


class DuplicatePaymentWarning(BaseModel):
    payment_id: int
    reason: Literal["EXACT_PAYMENT_REFERENCE", "EXACT_AMOUNT_CURRENCY_DATE"]
    message: str


class PaymentOperationSummary(BaseModel):
    invoice_total: Decimal
    existing_active_paid_amount: Decimal
    proposed_payment_amount: Decimal
    projected_total_paid_amount: Decimal
    projected_overpaid_amount: Decimal


class OverpaymentWarning(PaymentOperationSummary):
    code: Literal["OVERPAYMENT_CONFIRMATION_REQUIRED"] = "OVERPAYMENT_CONFIRMATION_REQUIRED"
    message: str = "The proposed payment exceeds the invoice total."


class OverpaymentConfirmationDetail(OverpaymentWarning):
    duplicate_warnings: list[DuplicatePaymentWarning]


class PaymentConflictResponse(BaseModel):
    detail: OverpaymentConfirmationDetail | str


class PaymentCreateResponse(BaseModel):
    payment: RecordedPaymentResponse
    allocation: PaymentAllocationResponse
    duplicate_warnings: list[DuplicatePaymentWarning]
    overpayment_warning: OverpaymentWarning | None
    invoice_summary: PaymentOperationSummary
