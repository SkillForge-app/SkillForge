"""BE-17 project ownership

Revision ID: be17_project_ownership
Revises: be10_merge_heads
Create Date: 2026-12-06 02:39:57.395109

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'be17_project_ownership'
down_revision: Union[str, Sequence[str], None] = 'be10_merge_heads'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "projects",
        sa.Column(
            "owner_id",
            sa.UUID(),
            nullable=True,
        ),
    )

    op.create_foreign_key(
        "fk_projects_owner",
        "projects",
        "users",
        ["owner_id"],
        ["id"],
        ondelete="RESTRICT",
    )

    op.create_index(
        "ix_projects_owner_id",
        "projects",
        ["owner_id"],
    )


def downgrade() -> None:
    op.drop_index(
        "ix_projects_owner_id",
        table_name="projects",
    )

    op.drop_constraint(
        "fk_projects_owner",
        "projects",
        type_="foreignkey",
    )

    op.drop_column("projects", "owner_id")
