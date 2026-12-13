"""Add registry package retention state."""

import sqlalchemy as sa
from alembic import op

revision = "be_retention_state"
down_revision = "be09_descriptions"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "packages",
        sa.Column(
            "deletion_status",
            sa.String(30),
            nullable=False,
            server_default="active",
        ),
    )
    op.add_column(
        "packages",
        sa.Column(
            "pending_deletion_at",
            sa.DateTime(timezone=True),
        ),
    )
    op.add_column(
        "packages",
        sa.Column("deleted_at", sa.DateTime(timezone=True)),
    )
    op.add_column(
        "packages",
        sa.Column(
            "deletion_attempts",
            sa.Integer(),
            nullable=False,
            server_default="0",
        ),
    )
    op.create_check_constraint(
        "chk_registry_package_deletion_status",
        "packages",
        "deletion_status IN ('active', 'pending_deletion', 'deleted')",
    )
    op.create_check_constraint(
        "chk_registry_package_deletion_attempts",
        "packages",
        "deletion_attempts >= 0",
    )
    op.create_check_constraint(
        "chk_registry_package_deletion_dates",
        "packages",
        "(deletion_status = 'active' AND pending_deletion_at IS NULL "
        "AND deleted_at IS NULL) OR "
        "(deletion_status = 'pending_deletion' "
        "AND pending_deletion_at IS NOT NULL AND deleted_at IS NULL) OR "
        "(deletion_status = 'deleted' "
        "AND pending_deletion_at IS NOT NULL "
        "AND deleted_at >= pending_deletion_at AND deleted_at IS NOT NULL)",
    )
    op.create_index(
        "idx_registry_package_deletion_status",
        "packages",
        ["deletion_status"],
    )


def downgrade() -> None:
    op.execute("""
        DO $$
        BEGIN
            IF EXISTS (
                SELECT 1 FROM packages
                WHERE deletion_status <> 'active'
            ) THEN
                RAISE EXCEPTION 'Retention state must be preserved';
            END IF;
        END $$;
    """)
    op.drop_index(
        "idx_registry_package_deletion_status",
        table_name="packages",
    )
    for name in (
        "chk_registry_package_deletion_dates",
        "chk_registry_package_deletion_attempts",
        "chk_registry_package_deletion_status",
    ):
        op.drop_constraint(name, "packages", type_="check")

    for column in (
        "deletion_attempts",
        "deleted_at",
        "pending_deletion_at",
        "deletion_status",
    ):
        op.drop_column("packages", column)
