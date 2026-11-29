from datetime import datetime

from sqlalchemy import (
    CheckConstraint,
    Column,
    DateTime,
    ForeignKey,
    Integer,
    Numeric,
)
from sqlalchemy.orm import relationship

from app.core.database import Base


class PaymentAllocation(Base):
    __tablename__ = "payment_allocations"
    __table_args__ = (
        CheckConstraint(
            '"allocatedAmount" > 0',
            name="ck_payment_allocations_allocated_amount_positive",
        ),
    )

    id = Column(Integer, primary_key=True)
    paymentId = Column(
        "paymentId",
        Integer,
        ForeignKey("payments.id", ondelete="CASCADE", onupdate="CASCADE"),
        nullable=False,
        index=True,
    )
    invoiceId = Column(
        "invoiceId",
        Integer,
        ForeignKey("invoices.id", ondelete="RESTRICT", onupdate="CASCADE"),
        nullable=False,
        index=True,
    )
    allocatedAmount = Column("allocatedAmount", Numeric(14, 2), nullable=False)
    createdAt = Column(
        "createdAt",
        DateTime,
        nullable=False,
        default=datetime.utcnow,
    )
    updatedAt = Column(
        "updatedAt",
        DateTime,
        nullable=False,
        default=datetime.utcnow,
        onupdate=datetime.utcnow,
    )

    payment = relationship("Payment", back_populates="allocations")
    invoice = relationship("Invoice", back_populates="allocations")
