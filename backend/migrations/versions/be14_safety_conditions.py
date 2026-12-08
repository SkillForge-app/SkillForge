"""BE-14: Persist safety screening conditions."""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "be14_safety_conditions"
down_revision = "be14_skill_moderation"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "design_runs",
        sa.Column(
            "safety_conditions",
            postgresql.JSONB(),
            nullable=False,
            server_default=sa.text("'[]'::jsonb"),
        ),
    )


def downgrade() -> None:
    op.drop_column("design_runs", "safety_conditions")
