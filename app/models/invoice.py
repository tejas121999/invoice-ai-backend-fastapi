from sqlalchemy import Column, DateTime, ForeignKey, Integer, Numeric, String, Text
from sqlalchemy.orm import relationship

from app.core.database import Base
from datetime import datetime


class Invoice(Base):
    __tablename__ = "invoices"

    id = Column(Integer, primary_key=True, index=True)
    fileName = Column(String(512), nullable=False)
    filePath = Column(String(1024), nullable=False)
    fileType = Column(String(128))
    uploadStatus = Column(String(64))
    processingStatus = Column(String(64))
    uploadedBy = Column(Integer, ForeignKey(
        "users.id", ondelete="SET NULL", onupdate="CASCADE"))
    uploadedAt = Column(DateTime)
    processedAt = Column(DateTime)
    reviewedAt = Column(DateTime)
    rawText = Column(Text)
    paidAmount = Column(
        Numeric(14, 2),
        nullable=False,
        default=0,
        server_default="0",
    )
    paymentStatus = Column(
        String(32),
        nullable=False,
        default="unpaid",
        server_default="unpaid",
    )
    # Midnight on the latest actual payment date among non-voided payments.
    lastPaymentAt = Column(DateTime)
    createdAt = Column(DateTime, default=datetime.utcnow)
    updatedAt = Column(DateTime, default=datetime.utcnow)

    payments = relationship(
        "Payment",
        back_populates="invoice",
        passive_deletes="all",
    )
    allocations = relationship(
        "PaymentAllocation",
        back_populates="invoice",
        passive_deletes="all",
    )
