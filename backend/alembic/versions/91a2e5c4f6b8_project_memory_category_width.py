"""Allow the full geological observation memory category name.

Revision ID: 91a2e5c4f6b8
Revises: 7c9f4a2b1d10
Create Date: 2026-11-25
"""

from alembic import op
import sqlalchemy as sa


revision = "91a2e5c4f6b8"
down_revision = "7c9f4a2b1d10"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("project_memories") as batch_op:
        batch_op.alter_column("memory_type", existing_type=sa.String(length=20),
                              type_=sa.String(length=32), existing_nullable=False)


def downgrade() -> None:
    connection = op.get_bind()
    long_categories = connection.execute(sa.text(
        "SELECT COUNT(*) FROM project_memories WHERE LENGTH(memory_type) > 20"
    )).scalar_one()
    if long_categories:
        raise RuntimeError("Cannot shrink memory_type while categories longer than 20 characters exist.")
    with op.batch_alter_table("project_memories") as batch_op:
        batch_op.alter_column("memory_type", existing_type=sa.String(length=32),
                              type_=sa.String(length=20), existing_nullable=False)
