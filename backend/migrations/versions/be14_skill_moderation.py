"""BE-14: Skill moderation and takedown metadata."""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "be14_skill_moderation"
down_revision = "be13_be18_merge_heads"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "skills",
        sa.Column(
            "taken_down_at",
            sa.DateTime(timezone=True),
            nullable=True,
        ),
    )

    op.add_column(
        "skills",
        sa.Column(
            "taken_down_by",
            postgresql.UUID(as_uuid=True),
            nullable=True,
        ),
    )

    op.add_column(
        "skills",
        sa.Column(
            "takedown_reason",
            sa.Text(),
            nullable=True,
        ),
    )

    op.create_foreign_key(
        "fk_skills_taken_down_by",
        "skills",
        "users",
        ["taken_down_by"],
        ["id"],
        ondelete="RESTRICT",
    )

    op.create_check_constraint(
        "chk_skill_takedown_private",
        "skills",
        "taken_down_at IS NULL OR is_public IS FALSE",
    )

    op.create_check_constraint(
        "chk_skill_takedown_metadata",
        "skills",
        "(taken_down_at IS NULL AND taken_down_by IS NULL "
        "AND takedown_reason IS NULL) OR "
        "(taken_down_at IS NOT NULL AND taken_down_by IS NOT NULL "
        "AND takedown_reason IS NOT NULL "
        "AND length(trim(takedown_reason)) BETWEEN 1 AND 1000)",
    )


def downgrade() -> None:
    op.drop_constraint(
        "chk_skill_takedown_metadata",
        "skills",
        type_="check",
    )
    op.drop_constraint(
        "chk_skill_takedown_private",
        "skills",
        type_="check",
    )
    op.drop_constraint(
        "fk_skills_taken_down_by",
        "skills",
        type_="foreignkey",
    )
    op.drop_column("skills", "takedown_reason")
    op.drop_column("skills", "taken_down_by")
    op.drop_column("skills", "taken_down_at")
