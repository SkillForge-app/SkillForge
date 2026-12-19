"""Add administrative retention hold to skills."""

import sqlalchemy as sa
from alembic import op


revision = "be_retention_hold"
down_revision = "be_retention_results"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "skills",
        sa.Column(
            "retention_hold",
            sa.Boolean(),
            nullable=False,
            server_default=sa.false(),
        ),
    )

    op.add_column(
        "skills",
        sa.Column(
            "retention_hold_reason",
            sa.Text(),
            nullable=True,
        ),
    )


def downgrade() -> None:
    op.drop_column("skills", "retention_hold_reason")
    op.drop_column("skills", "retention_hold")
