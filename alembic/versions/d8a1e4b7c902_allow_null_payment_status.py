"""Allow recorded payments without a legacy attempt status.

Revision ID: d8a1e4b7c902
Revises: c3f0a9b2d417
"""

from alembic import context, op
import sqlalchemy as sa

revision = "d8a1e4b7c902"
down_revision = "c3f0a9b2d417"
branch_labels = None
depends_on = None


def upgrade() -> None:
    if context.is_offline_mode():
        raise RuntimeError("This migration requires online historical-data checks.")
    bind = op.get_bind()
    if bind.dialect.name == "postgresql":
        op.execute("LOCK TABLE payments, payment_allocations IN ACCESS EXCLUSIVE MODE")
    for table in ("payments", "payment_allocations"):
        if bind.execute(sa.text(f"SELECT EXISTS (SELECT 1 FROM {table})")).scalar():
            raise RuntimeError(
                f"Cannot migrate with existing {table}; historical records need review."
            )
    op.alter_column(
        "payments", "status", existing_type=sa.String(length=32), nullable=True
    )


def downgrade() -> None:
    op.alter_column(
        "payments", "status", existing_type=sa.String(length=32), nullable=False
    )
