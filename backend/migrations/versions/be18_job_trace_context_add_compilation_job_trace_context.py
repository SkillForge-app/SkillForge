"""Add compilation job trace context.

Revision ID: be18_job_trace_context
Revises: be17_project_ownership
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql


revision = "be18_job_trace_context"
down_revision = "be17_project_ownership"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "jobs",
        sa.Column(
            "trace_context",
            postgresql.JSONB(),
            nullable=True,
        ),
    )


def downgrade() -> None:
    op.drop_column("jobs", "trace_context")
