"""P0-1: safety_block_log, one row per request the safety screen blocked.

Only ids, stage, error_code, category, usage and created_at: no request text.
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "p0_safety_block_log"
down_revision = "be14_retention_merge"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "safety_block_log",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            primary_key=True,
            server_default=sa.text("gen_random_uuid()"),
        ),
        sa.Column("user_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("project_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("design_run_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("stage", sa.String(20), nullable=False),
        sa.Column("error_code", sa.String(30), nullable=False),
        sa.Column("category", sa.String(40), nullable=True),
        sa.Column(
            "calls", sa.Integer(), nullable=False, server_default=sa.text("0")
        ),
        sa.Column(
            "input_tokens",
            sa.Integer(),
            nullable=False,
            server_default=sa.text("0"),
        ),
        sa.Column(
            "output_tokens",
            sa.Integer(),
            nullable=False,
            server_default=sa.text("0"),
        ),
        sa.Column(
            "cost_usd", sa.Float(), nullable=False, server_default=sa.text("0")
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("CURRENT_TIMESTAMP"),
        ),
        sa.CheckConstraint(
            "stage IN ('analyze', 'clarify')",
            name="chk_safety_block_stage",
        ),
        sa.CheckConstraint(
            "error_code IN ('request_blocked', 'spec_rejected')",
            name="chk_safety_block_error_code",
        ),
        sa.CheckConstraint(
            "calls >= 0 AND input_tokens >= 0 AND output_tokens >= 0",
            name="chk_safety_block_counts",
        ),
        sa.CheckConstraint(
            "cost_usd >= 0 AND cost_usd < 'Infinity'::float8",
            name="chk_safety_block_cost",
        ),
    )

    op.create_index(
        "idx_safety_block_user_created",
        "safety_block_log",
        ["user_id", "created_at"],
    )
    op.create_index(
        "idx_safety_block_project",
        "safety_block_log",
        ["project_id"],
    )


def downgrade() -> None:
    op.drop_index("idx_safety_block_project", table_name="safety_block_log")
    op.drop_index(
        "idx_safety_block_user_created", table_name="safety_block_log"
    )
    op.drop_table("safety_block_log")
