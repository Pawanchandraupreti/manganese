"""Persist LLM usage and API error telemetry.

Revision ID: 4b2d8f6a1c30
Revises: 91a2e5c4f6b8
Create Date: 2026-11-28
"""

from alembic import op
import sqlalchemy as sa


revision = "4b2d8f6a1c30"
down_revision = "91a2e5c4f6b8"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "llm_calls",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("project_id", sa.String(length=36), nullable=True),
        sa.Column("provider", sa.String(length=50), nullable=False),
        sa.Column("model", sa.String(length=100), nullable=False),
        sa.Column("agent_id", sa.String(length=50), nullable=True),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.Column("duration_ms", sa.Integer(), nullable=False),
        sa.Column("input_tokens", sa.Integer(), nullable=True),
        sa.Column("output_tokens", sa.Integer(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(["project_id"], ["projects.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_llm_calls_project_created", "llm_calls", ["project_id", "created_at"])
    op.create_table(
        "api_error_events",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("user_id", sa.String(length=36), nullable=True),
        sa.Column("project_id", sa.String(length=36), nullable=True),
        sa.Column("method", sa.String(length=10), nullable=False),
        sa.Column("path", sa.String(length=500), nullable=False),
        sa.Column("status_code", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_api_error_events_created", "api_error_events", ["created_at"])
    op.create_index("ix_api_error_events_project_created", "api_error_events", ["project_id", "created_at"])


def downgrade() -> None:
    op.drop_index("ix_api_error_events_project_created", table_name="api_error_events")
    op.drop_index("ix_api_error_events_created", table_name="api_error_events")
    op.drop_table("api_error_events")
    op.drop_index("ix_llm_calls_project_created", table_name="llm_calls")
    op.drop_table("llm_calls")
