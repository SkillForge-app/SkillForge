"""BE-14: Preserve historical administrator identity during ledger replay."""

from alembic import op


revision = "be14_ledger_replay_fk"
down_revision = "be_retention_results"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.drop_constraint(
        "fk_skills_taken_down_by",
        "skills",
        type_="foreignkey",
    )


def downgrade() -> None:
    op.create_foreign_key(
        "fk_skills_taken_down_by",
        "skills",
        "users",
        ["taken_down_by"],
        ["id"],
        ondelete="RESTRICT",
    )
