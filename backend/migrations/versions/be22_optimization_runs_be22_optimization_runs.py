"""BE22 optimization runs."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "be22_optimization_runs"
down_revision = "be09_descriptions"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "optimization_runs",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column(
            "spec_version_id",
            postgresql.UUID(as_uuid=True),
            nullable=False,
        ),
        sa.Column(
            "evaluation_run_id",
            postgresql.UUID(as_uuid=True),
            nullable=False,
        ),
        sa.Column(
            "best_spec_version_id",
            postgresql.UUID(as_uuid=True),
            nullable=True,
        ),
        sa.Column(
            "status",
            sa.String(30),
            server_default=sa.text("'queued'"),
            nullable=False,
        ),
        sa.Column(
            "config",
            postgresql.JSONB(),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column(
            "result_data",
            postgresql.JSONB(),
            nullable=True,
        ),
        sa.Column(
            "summary",
            postgresql.JSONB(),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column(
            "usage",
            postgresql.JSONB(),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column(
            "started_at",
            sa.DateTime(timezone=True),
            nullable=True,
        ),
        sa.Column(
            "completed_at",
            sa.DateTime(timezone=True),
            nullable=True,
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.ForeignKeyConstraint(
            ["spec_version_id"],
            ["spec_versions.id"],
            name="fk_optimization_runs_spec_version",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["evaluation_run_id"],
            ["evaluation_runs.id"],
            name="fk_optimization_runs_evaluation",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["best_spec_version_id"],
            ["spec_versions.id"],
            name="fk_optimization_runs_best_spec",
            ondelete="RESTRICT",
        ),
        sa.CheckConstraint(
            "status IN ('queued', 'running', 'completed', 'failed', 'cancelled')",
            name="chk_optimization_run_status",
        ),
    )

    op.create_index(
        "idx_optimization_runs_spec_version_id",
        "optimization_runs",
        ["spec_version_id"],
    )

    op.create_index(
        "idx_optimization_runs_evaluation_run_id",
        "optimization_runs",
        ["evaluation_run_id"],
    )

    op.create_index(
        "idx_optimization_runs_status",
        "optimization_runs",
        ["status"],
    )

    op.create_index(
        "idx_optimization_runs_created_at",
        "optimization_runs",
        ["created_at"],
    )


def downgrade() -> None:
    op.drop_index(
        "idx_optimization_runs_created_at",
        table_name="optimization_runs",
    )
    op.drop_index(
        "idx_optimization_runs_status",
        table_name="optimization_runs",
    )
    op.drop_index(
        "idx_optimization_runs_evaluation_run_id",
        table_name="optimization_runs",
    )
    op.drop_index(
        "idx_optimization_runs_spec_version_id",
        table_name="optimization_runs",
    )
    op.drop_table("optimization_runs")
