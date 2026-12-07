"""Persist retry attempts for workflow tasks.

Revision ID: 7c9f4a2b1d10
Revises: 1b1841087e82
Create Date: 2026-11-25
"""

from alembic import op
import sqlalchemy as sa


revision = "7c9f4a2b1d10"
down_revision = "1b1841087e82"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("agent_tasks", sa.Column("attempt_count", sa.Integer(), nullable=False, server_default="0"))


def downgrade() -> None:
    op.drop_column("agent_tasks", "attempt_count")
