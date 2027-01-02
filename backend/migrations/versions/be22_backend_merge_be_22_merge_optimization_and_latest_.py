"""BE-22: Merge optimization and latest Backend migration heads

Revision ID: be22_backend_merge
Revises: be22_retention_merge, be_retention_results
Create Date: 2026-12-19 02:43:16.679818

"""
from typing import Sequence, Union



# revision identifiers, used by Alembic.
revision: str = 'be22_backend_merge'
down_revision: Union[str, Sequence[str], None] = ('be22_retention_merge', 'be_retention_results')
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    pass


def downgrade() -> None:
    """Downgrade schema."""
    pass
