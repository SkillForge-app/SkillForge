"""BE-14: Persistent moderation blocklist."""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "be14_takedown_blocklist"
down_revision = "be14_safety_conditions"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "moderation_blocklist",
        sa.Column(
            "fingerprint",
            sa.String(64),
            primary_key=True,
        ),
        sa.Column(
            "skill_id",
            postgresql.UUID(as_uuid=True),
            nullable=False,
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "fingerprint ~ '^[0-9a-f]{64}$'",
            name="chk_moderation_fingerprint",
        ),
    )


def downgrade() -> None:
    op.drop_table("moderation_blocklist")
