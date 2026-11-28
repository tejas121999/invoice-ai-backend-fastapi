from datetime import datetime
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class PaymentCreateRequest(BaseModel):
    amount: Decimal = Field(gt=0)
    currency: str = Field(min_length=1, max_length=8)
    idempotency_key: str = Field(min_length=1, max_length=100)
    payment_reference: str | None = Field(default=None, max_length=128)


class PaymentStatusUpdateRequest(BaseModel):
    status: Literal["successful", "failed"]
    payment_reference: str | None = Field(default=None, max_length=128)
    failure_reason: str | None = Field(default=None, max_length=500)


class PaymentResponse(BaseModel):
    id: int
    invoiceId: int
    amount: Decimal
    currency: str
    status: str
    idempotencyKey: str
    paymentReference: str | None
    failureReason: str | None
    createdBy: int
    attemptedAt: datetime
    statusUpdatedAt: datetime
    successfulAt: datetime | None
    createdAt: datetime
    updatedAt: datetime

    model_config = ConfigDict(from_attributes=True)
