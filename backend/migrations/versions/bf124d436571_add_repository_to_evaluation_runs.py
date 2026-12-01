"""add repository to evaluation runs

Revision ID: bf124d436571
Revises: b833c7144c42
Create Date: 2026-12-01 18:26:20.646228

"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


# revision identifiers, used by Alembic.
revision: str = "bf124d436571"
down_revision: Union[str, Sequence[str], None] = "b833c7144c42"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "evaluation_runs",
        sa.Column(
            "repository_id",
            postgresql.UUID(as_uuid=True),
            nullable=True,
        ),
    )

    op.create_foreign_key(
        "fk_evaluation_runs_repository",
        "evaluation_runs",
        "repositories",
        ["repository_id"],
        ["id"],
        ondelete="RESTRICT",
    )

    op.create_index(
        "idx_evaluation_runs_repository_id",
        "evaluation_runs",
        ["repository_id"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index(
        "idx_evaluation_runs_repository_id",
        table_name="evaluation_runs",
    )

    op.drop_constraint(
        "fk_evaluation_runs_repository",
        "evaluation_runs",
        type_="foreignkey",
    )

    op.drop_column(
        "evaluation_runs",
        "repository_id",
    )