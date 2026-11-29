from datetime import datetime

from sqlalchemy import (
    CheckConstraint,
    Column,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    UniqueConstraint,
)
from sqlalchemy.orm import relationship

from app.core.database import Base


class Payment(Base):
    __tablename__ = "payments"
    __table_args__ = (
        CheckConstraint("amount > 0", name="ck_payments_amount_positive"),
        CheckConstraint(
            "status IN ('pending', 'successful', 'failed')",
            name="ck_payments_status_valid",
        ),
        CheckConstraint(
            '("voidedAt" IS NULL AND "voidedBy" IS NULL '
            'AND "voidReason" IS NULL) OR '
            '("voidedAt" IS NOT NULL AND "voidedBy" IS NOT NULL '
            'AND "voidReason" IS NOT NULL)',
            name="ck_payments_void_state_consistent",
        ),
        UniqueConstraint(
            "idempotencyKey",
            name="uq_payments_idempotency_key",
        ),
        Index(
            "ix_payments_invoiceId_voidedAt",
            "invoiceId",
            "voidedAt",
        ),
    )

    id = Column(Integer, primary_key=True)
    invoiceId = Column(
        "invoiceId",
        Integer,
        ForeignKey("invoices.id", ondelete="RESTRICT", onupdate="CASCADE"),
        nullable=False,
    )
    amount = Column(Numeric(14, 2), nullable=False)
    currency = Column(String(8), nullable=False)
    status = Column(String(32), nullable=True)
    idempotencyKey = Column(
        "idempotencyKey",
        String(100),
        nullable=False,
    )
    paymentReference = Column("paymentReference", String(128))
    paymentDate = Column("paymentDate", Date, nullable=True, index=True)
    paymentRunId = Column("paymentRunId", String(128), nullable=True)
    failureReason = Column("failureReason", String(500))
    createdBy = Column(
        "createdBy",
        Integer,
        ForeignKey("users.id", ondelete="RESTRICT", onupdate="CASCADE"),
        nullable=False,
    )
    attemptedAt = Column("attemptedAt", DateTime, nullable=False, default=datetime.utcnow)
    statusUpdatedAt = Column(
        "statusUpdatedAt",
        DateTime,
        nullable=False,
        default=datetime.utcnow,
    )
    successfulAt = Column("successfulAt", DateTime)
    voidedAt = Column("voidedAt", DateTime, nullable=True)
    voidedBy = Column(
        "voidedBy",
        Integer,
        ForeignKey("users.id", ondelete="RESTRICT", onupdate="CASCADE"),
        nullable=True,
    )
    voidReason = Column("voidReason", String(500), nullable=True)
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

    invoice = relationship("Invoice", back_populates="payments")
    creator = relationship("User", foreign_keys=[createdBy])
    voider = relationship("User", foreign_keys=[voidedBy])
    allocations = relationship(
        "PaymentAllocation",
        back_populates="payment",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )


from app.models.payment_allocation import PaymentAllocation  # noqa: E402,F401
