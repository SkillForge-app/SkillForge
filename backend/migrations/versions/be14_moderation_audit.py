"""BE-14: Persistent moderation audit records."""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "be14_moderation_audit"
down_revision = "be14_package_blocklist"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "moderation_audit_log",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            primary_key=True,
            server_default=sa.text("gen_random_uuid()"),
        ),
        sa.Column(
            "skill_id",
            postgresql.UUID(as_uuid=True),
            nullable=False,
        ),
        sa.Column(
            "admin_id",
            postgresql.UUID(as_uuid=True),
            nullable=False,
        ),
        sa.Column(
            "action",
            sa.String(30),
            nullable=False,
        ),
        sa.Column(
            "reason",
            sa.Text(),
            nullable=False,
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("CURRENT_TIMESTAMP"),
        ),
        sa.CheckConstraint(
            "action IN ('takedown')",
            name="chk_moderation_audit_action",
        ),
        sa.CheckConstraint(
            "length(trim(reason)) BETWEEN 1 AND 1000",
            name="chk_moderation_audit_reason",
        ),
    )

    op.create_index(
        "idx_moderation_audit_skill",
        "moderation_audit_log",
        ["skill_id"],
    )


def downgrade() -> None:
    op.drop_table("moderation_audit_log")
