"""Support Google sign-in.

Revision ID: 20261127_0002
Revises: 20261127_0001
Create Date: 2026-11-27
"""

from alembic import op
import sqlalchemy as sa


revision = "20261127_0002"
down_revision = "20261127_0001"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("users", sa.Column("google_sub", sa.String(length=255), nullable=True))
    with op.batch_alter_table("users") as batch_op:
        batch_op.alter_column(
            "password_hash",
            existing_type=sa.String(length=256),
            nullable=True,
        )
    op.create_index("ix_users_google_sub", "users", ["google_sub"], unique=True)


def downgrade():
    connection = op.get_bind()
    google_only_users = connection.execute(
        sa.text("SELECT COUNT(*) FROM users WHERE password_hash IS NULL")
    ).scalar_one()
    if google_only_users:
        raise RuntimeError(
            "Cannot remove Google sign-in while Google-only accounts exist."
        )
    op.drop_index("ix_users_google_sub", table_name="users")
    with op.batch_alter_table("users") as batch_op:
        batch_op.alter_column(
            "password_hash",
            existing_type=sa.String(length=256),
            nullable=False,
        )
        batch_op.drop_column("google_sub")
