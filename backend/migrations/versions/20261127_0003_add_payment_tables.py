"""Add parking_rates and payments tables.

Revision ID: 20261127_0003
Revises: 20261127_0002
Create Date: 2026-11-27
"""

from alembic import op
import sqlalchemy as sa


revision = "20261127_0003"
down_revision = "20261127_0002"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "parking_rates",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("vehicle_type", sa.String(length=50), nullable=False),
        sa.Column("rate_per_hour", sa.Float(), nullable=False),
        sa.Column("min_charge_hours", sa.Float(), nullable=False),
        sa.Column("max_daily_rate", sa.Float(), nullable=True),
        sa.Column("is_active", sa.Boolean(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index(
        "ix_parking_rates_vehicle_type", "parking_rates", ["vehicle_type"], unique=True
    )

    op.create_table(
        "payments",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("booking_id", sa.Integer(), nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("vehicle_type", sa.String(length=50), nullable=False),
        sa.Column("duration_hours", sa.Float(), nullable=False),
        sa.Column("amount", sa.Float(), nullable=False),
        sa.Column("transaction_id", sa.String(length=64), nullable=False),
        sa.Column("receipt_number", sa.String(length=64), nullable=True),
        sa.Column("payment_method", sa.String(length=30), nullable=False),
        sa.Column("payment_status", sa.String(length=20), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("paid_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("ix_payments_booking_id", "payments", ["booking_id"], unique=False)
    op.create_index("ix_payments_user_id", "payments", ["user_id"], unique=False)
    op.create_index("ix_payments_transaction_id", "payments", ["transaction_id"], unique=True)
    op.create_index("ix_payments_receipt_number", "payments", ["receipt_number"], unique=True)


def downgrade():
    op.drop_index("ix_payments_receipt_number", table_name="payments")
    op.drop_index("ix_payments_transaction_id", table_name="payments")
    op.drop_index("ix_payments_user_id", table_name="payments")
    op.drop_index("ix_payments_booking_id", table_name="payments")
    op.drop_table("payments")

    op.drop_index("ix_parking_rates_vehicle_type", table_name="parking_rates")
    op.drop_table("parking_rates")
