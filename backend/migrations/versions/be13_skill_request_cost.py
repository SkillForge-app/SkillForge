"""BE-13: Persist cumulative skill request cost."""

from alembic import op
import sqlalchemy as sa

revision = "be13_skill_request_cost"
down_revision = "be11_embedding_version"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "skill_requests",
        sa.Column(
            "cost_usd",
            sa.Float(),
            nullable=False,
            server_default=sa.text("0"),
        ),
    )

    op.create_check_constraint(
        "ck_skill_request_cost_nonnegative",
        "skill_requests",
        "cost_usd >= 0 AND cost_usd < 'Infinity'::float8",
    )


def downgrade() -> None:
    op.drop_constraint(
        "ck_skill_request_cost_nonnegative",
        "skill_requests",
        type_="check",
    )

    op.drop_column("skill_requests", "cost_usd")
