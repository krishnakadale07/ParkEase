"""Add admin console tables and link fields on users/bookings.

Revision ID: 20261127_0004
Revises: 20261127_0003
Create Date: 2026-11-27
"""

from alembic import op
import sqlalchemy as sa


revision = "20261127_0004"
down_revision = "20261127_0003"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "locations",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("name", sa.String(length=120), nullable=False),
        sa.Column("address", sa.String(length=255), nullable=False),
        sa.Column("city", sa.String(length=80), nullable=False),
        sa.Column("total_slots", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("hourly_rate", sa.Float(), nullable=False, server_default="0"),
        sa.Column("status", sa.String(length=20), nullable=False, server_default="Active"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )

    op.create_table(
        "slots",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("location_id", sa.Integer(), nullable=False),
        sa.Column("slot_code", sa.String(length=32), nullable=False),
        sa.Column("vehicle_type", sa.String(length=30), nullable=False, server_default="Car"),
        sa.Column("status", sa.String(length=20), nullable=False, server_default="Available"),
        sa.ForeignKeyConstraint(["location_id"], ["locations.id"], ondelete="CASCADE"),
        sa.UniqueConstraint("location_id", "slot_code", name="uq_slots_location_code"),
    )
    op.create_index("ix_slots_location_id", "slots", ["location_id"], unique=False)

    op.create_table(
        "settings",
        sa.Column("key", sa.String(length=64), primary_key=True),
        sa.Column("value", sa.String(length=500), nullable=False),
    )

    with op.batch_alter_table("users") as batch_op:
        batch_op.add_column(sa.Column("phone", sa.String(length=30), nullable=True))
        batch_op.add_column(
            sa.Column("status", sa.String(length=20), nullable=False, server_default="Active")
        )

    with op.batch_alter_table("bookings") as batch_op:
        batch_op.add_column(sa.Column("booking_code", sa.String(length=32), nullable=True))
        batch_op.add_column(sa.Column("slot_id", sa.Integer(), nullable=True))
        batch_op.create_unique_constraint("uq_bookings_booking_code", ["booking_code"])
        batch_op.create_index("ix_bookings_slot_id", ["slot_id"], unique=False)
        batch_op.create_foreign_key(
            "fk_bookings_slot_id", "slots", ["slot_id"], ["id"]
        )


def downgrade():
    with op.batch_alter_table("bookings") as batch_op:
        batch_op.drop_constraint("fk_bookings_slot_id", type_="foreignkey")
        batch_op.drop_index("ix_bookings_slot_id")
        batch_op.drop_constraint("uq_bookings_booking_code", type_="unique")
        batch_op.drop_column("slot_id")
        batch_op.drop_column("booking_code")

    with op.batch_alter_table("users") as batch_op:
        batch_op.drop_column("status")
        batch_op.drop_column("phone")

    op.drop_table("settings")
    op.drop_index("ix_slots_location_id", table_name="slots")
    op.drop_table("slots")
    op.drop_table("locations")
