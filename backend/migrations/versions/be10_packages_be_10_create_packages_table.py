"""BE-10 create packages table."""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision = "be10_packages"
down_revision = "bf124d436571"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "compilation_packages",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column(
            "compilation_id",
            postgresql.UUID(as_uuid=True),
            nullable=False,
        ),
        sa.Column("object_key", sa.Text(), nullable=False),
        sa.Column("checksum", sa.String(64), nullable=False),
        sa.Column("size_bytes", sa.Integer(), nullable=False),
        sa.Column("file_count", sa.Integer(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.ForeignKeyConstraint(
            ["compilation_id"],
            ["compilations.id"],
            name="fk_packages_compilation",
            ondelete="CASCADE",
        ),
        sa.UniqueConstraint(
            "compilation_id",
            name="uq_packages_compilation",
        ),
        sa.UniqueConstraint(
            "object_key",
            name="uq_packages_object_key",
        ),
        sa.CheckConstraint(
            "size_bytes > 0",
            name="chk_packages_size_positive",
        ),
        sa.CheckConstraint(
            "file_count > 0",
            name="chk_packages_file_count_positive",
        ),
        sa.CheckConstraint(
            "checksum ~ '^[0-9a-f]{64}$'",
            name="chk_packages_checksum",
        ),
    )


def downgrade() -> None:
    op.drop_table("compilation_packages")
