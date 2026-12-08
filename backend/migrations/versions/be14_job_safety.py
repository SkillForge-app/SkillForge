"""BE-14: Persist job safety clearance and screening usage."""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "be14_job_safety"
down_revision = "be14_moderation_audit"
branch_labels = None
depends_on = None


def upgrade() -> None:
    for table in ("jobs", "evaluation_runs"):
        op.add_column(
            table,
            sa.Column(
                "safety_conditions",
                postgresql.JSONB(),
                nullable=True,
            ),
        )

        op.add_column(
            table,
            sa.Column(
                "screening_usage",
                postgresql.JSONB(),
                nullable=True,
            ),
        )

        op.create_check_constraint(
            f"chk_{table}_safety_conditions",
            table,
            "safety_conditions IS NULL OR "
            "jsonb_typeof(safety_conditions) = 'array'",
        )

        op.create_check_constraint(
            f"chk_{table}_screening_usage",
            table,
            "screening_usage IS NULL OR "
            "jsonb_typeof(screening_usage) = 'object'",
        )


def downgrade() -> None:
    for table in ("evaluation_runs", "jobs"):
        op.drop_constraint(
            f"chk_{table}_screening_usage",
            table,
            type_="check",
        )

        op.drop_constraint(
            f"chk_{table}_safety_conditions",
            table,
            type_="check",
        )

        op.drop_column(table, "screening_usage")
        op.drop_column(table, "safety_conditions")
