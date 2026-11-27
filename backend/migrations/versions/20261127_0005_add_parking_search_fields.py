"""Add latitude, longitude, and operating hours to locations.

Revision ID: 20261127_0005
Revises: 20261127_0004
Create Date: 2026-11-27
"""

from alembic import op
import sqlalchemy as sa


revision = "20261127_0005"
down_revision = "20261127_0004"
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table("locations") as batch_op:
        batch_op.add_column(sa.Column("latitude", sa.Float(), nullable=True))
        batch_op.add_column(sa.Column("longitude", sa.Float(), nullable=True))
        batch_op.add_column(
            sa.Column(
                "opening_time",
                sa.String(length=10),
                nullable=False,
                server_default="06:00",
            )
        )
        batch_op.add_column(
            sa.Column(
                "closing_time",
                sa.String(length=10),
                nullable=False,
                server_default="23:00",
            )
        )


def downgrade():
    with op.batch_alter_table("locations") as batch_op:
        batch_op.drop_column("closing_time")
        batch_op.drop_column("opening_time")
        batch_op.drop_column("longitude")
        batch_op.drop_column("latitude")
