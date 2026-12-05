"""BE-06 merge backend migration heads

Revision ID: be06_merge_heads
Revises: be05_request_analysis, c82a6f90d143
Create Date: 2026-12-06 01:22:31.654730

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'be06_merge_heads'
down_revision: Union[str, Sequence[str], None] = ('be05_request_analysis', 'c82a6f90d143')
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    pass


def downgrade() -> None:
    """Downgrade schema."""
    pass
