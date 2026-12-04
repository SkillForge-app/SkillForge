"""BE-06: Add queue execution identity.

Revision ID: c82a6f90d143
Revises: fdf0f1be1cc2
"""

from alembic import op
import sqlalchemy as sa


revision = "c82a6f90d143"
down_revision = "fdf0f1be1cc2"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "design_runs",
        sa.Column(
            "queue_job_id",
            sa.String(length=36),
            nullable=True,
        ),
    )


def downgrade() -> None:
    op.drop_column(
        "design_runs",
        "queue_job_id",
    )