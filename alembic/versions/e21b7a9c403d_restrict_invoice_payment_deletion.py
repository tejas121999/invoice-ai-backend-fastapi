"""Prevent invoice deletion from cascading into payment history.

Revision ID: e21b7a9c403d
Revises: d8a1e4b7c902
"""

from alembic import op

revision = "e21b7a9c403d"
down_revision = "d8a1e4b7c902"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.drop_constraint("payments_invoiceId_fkey", "payments", type_="foreignkey")
    op.create_foreign_key(
        "payments_invoiceId_fkey", "payments", "invoices",
        ["invoiceId"], ["id"], onupdate="CASCADE", ondelete="RESTRICT",
    )
    op.drop_constraint(
        "payment_allocations_invoiceId_fkey", "payment_allocations", type_="foreignkey"
    )
    op.create_foreign_key(
        "payment_allocations_invoiceId_fkey", "payment_allocations", "invoices",
        ["invoiceId"], ["id"], onupdate="CASCADE", ondelete="RESTRICT",
    )


def downgrade() -> None:
    op.drop_constraint(
        "payment_allocations_invoiceId_fkey", "payment_allocations", type_="foreignkey"
    )
    op.create_foreign_key(
        "payment_allocations_invoiceId_fkey", "payment_allocations", "invoices",
        ["invoiceId"], ["id"], onupdate="CASCADE", ondelete="CASCADE",
    )
    op.drop_constraint("payments_invoiceId_fkey", "payments", type_="foreignkey")
    op.create_foreign_key(
        "payments_invoiceId_fkey", "payments", "invoices",
        ["invoiceId"], ["id"], onupdate="CASCADE", ondelete="CASCADE",
    )
