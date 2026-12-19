"""BE-11: Persist gap check results and decisions."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "be11_gap_state"
down_revision = "be_retention_metadata"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "design_runs",
        sa.Column(
            "gap_check_enabled",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("false"),
        ),
    )
    op.add_column(
        "design_runs",
        sa.Column("gap_result", JSONB(), nullable=True),
    )
    op.add_column(
        "design_runs",
        sa.Column("gap_decision", JSONB(), nullable=True),
    )

    op.drop_constraint(
        "chk_design_run_status",
        "design_runs",
        type_="check",
    )
    op.create_check_constraint(
        "chk_design_run_status",
        "design_runs",
        "status IN ('queued', 'running', 'needs_input', "
        "'awaiting_decision', 'completed', 'blocked', "
        "'retry_later', 'failed')",
    )


def downgrade() -> None:
    op.execute("""
        DO $$
        BEGIN
            IF EXISTS (
                SELECT 1 FROM design_runs
                WHERE gap_check_enabled
                OR status = 'awaiting_decision'
            ) THEN
                RAISE EXCEPTION 'Gap check data exists';
            END IF;
        END $$;
    """)

    op.drop_constraint(
        "chk_design_run_status",
        "design_runs",
        type_="check",
    )
    op.create_check_constraint(
        "chk_design_run_status",
        "design_runs",
        "status IN ('queued', 'running', 'needs_input', "
        "'completed', 'blocked', 'retry_later', 'failed')",
    )

    op.drop_column("design_runs", "gap_decision")
    op.drop_column("design_runs", "gap_result")
    op.drop_column("design_runs", "gap_check_enabled")
