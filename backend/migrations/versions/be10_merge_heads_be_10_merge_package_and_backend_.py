"""BE-10 merge package and backend migration heads

Revision ID: be10_merge_heads
Revises: be06_merge_heads, be10_packages
Create Date: 2026-12-06 01:43:30.363530

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'be10_merge_heads'
down_revision: Union[str, Sequence[str], None] = ('be06_merge_heads', 'be10_packages')
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    pass


def downgrade() -> None:
    """Downgrade schema."""
    pass
