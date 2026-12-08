"""BE09 persist platform descriptions."""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "be09_descriptions"
down_revision = "be14_job_safety"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "spec_versions",
        sa.Column(
            "descriptions",
            postgresql.JSONB(),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
    )


def downgrade() -> None:
    op.drop_column("spec_versions", "descriptions")
