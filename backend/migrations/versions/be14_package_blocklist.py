"""BE-14: Persist blocked package checksums."""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "be14_package_blocklist"
down_revision = "be14_takedown_blocklist"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "moderation_package_blocklist",
        sa.Column(
            "checksum",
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
            "checksum ~ '^[0-9a-f]{64}$'",
            name="chk_moderation_package_checksum",
        ),
    )

    op.execute("""
        INSERT INTO moderation_package_blocklist (
            checksum, skill_id
        )
        SELECT p.checksum, s.id
        FROM packages p
        JOIN skill_versions v
            ON v.id = p.skill_version_id
        JOIN skills s
            ON s.id = v.skill_id
        WHERE s.taken_down_at IS NOT NULL
        ON CONFLICT (checksum) DO NOTHING
    """)


def downgrade() -> None:
    op.drop_table("moderation_package_blocklist")
