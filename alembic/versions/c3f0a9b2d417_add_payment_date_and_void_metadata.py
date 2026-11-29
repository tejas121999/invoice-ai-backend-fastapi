"""add payment date and void metadata

Revision ID: c3f0a9b2d417
Revises: b6d4f7a9c201
Create Date: 2026-11-29 15:11:16.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "c3f0a9b2d417"
down_revision: Union[str, Sequence[str], None] = "b6d4f7a9c201"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


VOID_STATE_CONSTRAINT = (
    '("voidedAt" IS NULL AND "voidedBy" IS NULL '
    'AND "voidReason" IS NULL) OR '
    '("voidedAt" IS NOT NULL AND "voidedBy" IS NOT NULL '
    'AND "voidReason" IS NOT NULL)'
)


def upgrade() -> None:
    """Add payment-date and non-destructive void metadata."""
    with op.batch_alter_table("payments") as batch_op:
        batch_op.add_column(sa.Column("paymentDate", sa.Date(), nullable=True))
        batch_op.add_column(sa.Column("voidedAt", sa.DateTime(), nullable=True))
        batch_op.add_column(sa.Column("voidedBy", sa.Integer(), nullable=True))
        batch_op.add_column(sa.Column("voidReason", sa.String(length=500), nullable=True))
        batch_op.create_foreign_key(
            "fk_payments_voidedBy_users",
            "users",
            ["voidedBy"],
            ["id"],
            onupdate="CASCADE",
            ondelete="RESTRICT",
        )
        batch_op.create_check_constraint(
            "ck_payments_void_state_consistent",
            VOID_STATE_CONSTRAINT,
        )
        batch_op.create_index(
            "ix_payments_paymentDate",
            ["paymentDate"],
            unique=False,
        )
        batch_op.create_index(
            "ix_payments_invoiceId_voidedAt",
            ["invoiceId", "voidedAt"],
            unique=False,
        )


def downgrade() -> None:
    """Remove payment-date and void metadata."""
    with op.batch_alter_table("payments") as batch_op:
        batch_op.drop_index("ix_payments_invoiceId_voidedAt")
        batch_op.drop_index("ix_payments_paymentDate")
        batch_op.drop_constraint(
            "ck_payments_void_state_consistent",
            type_="check",
        )
        batch_op.drop_constraint(
            "fk_payments_voidedBy_users",
            type_="foreignkey",
        )
        batch_op.drop_column("voidReason")
        batch_op.drop_column("voidedBy")
        batch_op.drop_column("voidedAt")
        batch_op.drop_column("paymentDate")
