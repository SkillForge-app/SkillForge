"""Track verified registry retention metadata."""

import sqlalchemy as sa
from alembic import op

revision = "be_retention_metadata"
down_revision = "be_retention_state"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "skill_versions",
        sa.Column("retention_successful", sa.Boolean(), nullable=True),
    )
    op.add_column(
        "skill_versions",
        sa.Column("retention_in_use", sa.Boolean(), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("skill_versions", "retention_in_use")
    op.drop_column("skill_versions", "retention_successful")
