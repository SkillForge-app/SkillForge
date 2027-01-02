"""P2-6: account deletion and project delete cascade.

- skills.user_id may be NULL: a published (or taken-down, held, packaged) skill
  whose author deleted the account stays in the registry with the owner
  detached, and author_deleted_at records when. A CHECK keeps the two in step.
- skills.request_id -> skill_requests is ON DELETE SET NULL, so the author's
  requests can go while the skill stays.
- storage_deletions: files (S3 package objects, artifact folders) that a
  project or account delete queued. The API purges them after the commit;
  what fails stays queued for `python -m backend.app.services.storage_purge`.

No other foreign key changes: the delete order is written out in
backend/app/services/project_deletion.py and account_deletion.py, and the
RESTRICT keys stay as a safety net.
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "p2_account_delete"
down_revision = "p0_safety_block_log"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.alter_column("skills", "user_id", nullable=True)
    op.add_column(
        "skills",
        sa.Column("author_deleted_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_check_constraint(
        "chk_skill_author_deleted",
        "skills",
        "(user_id IS NULL) = (author_deleted_at IS NOT NULL)",
    )

    # Created unnamed in 6f8be790320a, so PostgreSQL named it skills_request_id_fkey.
    op.drop_constraint("skills_request_id_fkey", "skills", type_="foreignkey")
    op.create_foreign_key(
        "fk_skills_request",
        "skills",
        "skill_requests",
        ["request_id"],
        ["id"],
        ondelete="SET NULL",
    )

    op.create_table(
        "storage_deletions",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            primary_key=True,
            server_default=sa.text("gen_random_uuid()"),
        ),
        sa.Column("kind", sa.String(20), nullable=False),
        sa.Column("target", sa.Text(), nullable=False),
        sa.Column("reason", sa.String(20), nullable=False),
        sa.Column("attempts", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column("last_error", sa.String(200), nullable=True),
        sa.Column(
            "next_attempt_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("CURRENT_TIMESTAMP"),
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("CURRENT_TIMESTAMP"),
        ),
        sa.UniqueConstraint("kind", "target", name="uq_storage_deletion_target"),
        sa.CheckConstraint(
            "kind IN ('s3_package', 'artifact_dir')",
            name="chk_storage_deletion_kind",
        ),
        sa.CheckConstraint(
            "reason IN ('project_deleted', 'account_deleted')",
            name="chk_storage_deletion_reason",
        ),
        sa.CheckConstraint("attempts >= 0", name="chk_storage_deletion_attempts"),
        sa.CheckConstraint(
            "length(target) BETWEEN 1 AND 1024",
            name="chk_storage_deletion_target",
        ),
    )
    op.create_index(
        "idx_storage_deletions_due",
        "storage_deletions",
        ["next_attempt_at"],
    )


def downgrade() -> None:
    # NOT NULL cannot come back while a skill has no owner: refuse rather than
    # invent an owner or delete the skill.
    op.execute(
        """
        DO $$
        BEGIN
            IF EXISTS (SELECT 1 FROM skills WHERE user_id IS NULL) THEN
                RAISE EXCEPTION
                    'p2_account_delete downgrade: skills with a deleted author exist';
            END IF;
        END
        $$
        """
    )

    op.drop_index("idx_storage_deletions_due", table_name="storage_deletions")
    op.drop_table("storage_deletions")

    op.drop_constraint("fk_skills_request", "skills", type_="foreignkey")
    op.create_foreign_key(
        "skills_request_id_fkey",
        "skills",
        "skill_requests",
        ["request_id"],
        ["id"],
    )

    op.drop_constraint("chk_skill_author_deleted", "skills", type_="check")
    op.drop_column("skills", "author_deleted_at")
    op.alter_column("skills", "user_id", nullable=False)
