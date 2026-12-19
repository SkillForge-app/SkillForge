"""BE-22: Merge optimization and retention migration heads

Revision ID: be22_retention_merge
Revises: be22_optimization_runs, be_retention_metadata
Create Date: 2026-12-14 19:27:23.611685

"""
from typing import Sequence, Union



# revision identifiers, used by Alembic.
revision: str = 'be22_retention_merge'
down_revision: Union[str, Sequence[str], None] = ('be22_optimization_runs', 'be_retention_metadata')
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    pass


def downgrade() -> None:
    """Downgrade schema."""
    pass
