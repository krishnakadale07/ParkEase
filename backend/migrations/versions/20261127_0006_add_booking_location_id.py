"""Add parking_location_id column to bookings.

Revision ID: 20261127_0006
Revises: 20261127_0005
Create Date: 2026-11-27
"""

from alembic import op
import sqlalchemy as sa


revision = "20261127_0006"
down_revision = "20261127_0005"
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table("bookings") as batch_op:
        batch_op.add_column(sa.Column("parking_location_id", sa.Integer(), nullable=True))
        batch_op.create_index(
            "ix_bookings_parking_location_id", ["parking_location_id"], unique=False
        )
        batch_op.create_foreign_key(
            "fk_bookings_parking_location_id",
            "locations",
            ["parking_location_id"],
            ["id"],
        )


def downgrade():
    with op.batch_alter_table("bookings") as batch_op:
        batch_op.drop_constraint("fk_bookings_parking_location_id", type_="foreignkey")
        batch_op.drop_index("ix_bookings_parking_location_id")
        batch_op.drop_column("parking_location_id")
