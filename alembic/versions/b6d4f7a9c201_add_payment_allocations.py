"""add payment allocations

Revision ID: b6d4f7a9c201
Revises: f5cd4edd405f
Create Date: 2026-11-29 03:26:07.474000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = "b6d4f7a9c201"
down_revision: Union[str, Sequence[str], None] = "f5cd4edd405f"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Add nullable payment run identifiers and payment allocations."""
    op.add_column(
        "payments",
        sa.Column("paymentRunId", sa.String(length=128), nullable=True),
    )
    op.create_table(
        "payment_allocations",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("paymentId", sa.Integer(), nullable=False),
        sa.Column("invoiceId", sa.Integer(), nullable=False),
        sa.Column("allocatedAmount", sa.Numeric(14, 2), nullable=False),
        sa.Column("createdAt", sa.DateTime(), nullable=False),
        sa.Column("updatedAt", sa.DateTime(), nullable=False),
        sa.CheckConstraint(
            '"allocatedAmount" > 0',
            name="ck_payment_allocations_allocated_amount_positive",
        ),
        sa.ForeignKeyConstraint(
            ["paymentId"],
            ["payments.id"],
            onupdate="CASCADE",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["invoiceId"],
            ["invoices.id"],
            onupdate="CASCADE",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_payment_allocations_paymentId",
        "payment_allocations",
        ["paymentId"],
        unique=False,
    )
    op.create_index(
        "ix_payment_allocations_invoiceId",
        "payment_allocations",
        ["invoiceId"],
        unique=False,
    )


def downgrade() -> None:
    """Remove payment allocations and payment run identifiers."""
    op.drop_index(
        "ix_payment_allocations_invoiceId",
        table_name="payment_allocations",
    )
    op.drop_index(
        "ix_payment_allocations_paymentId",
        table_name="payment_allocations",
    )
    op.drop_table("payment_allocations")
    op.drop_column("payments", "paymentRunId")
