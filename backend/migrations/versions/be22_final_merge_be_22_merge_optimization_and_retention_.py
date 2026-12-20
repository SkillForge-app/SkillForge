"""BE-22 merge optimization and retention heads

Revision ID: be22_final_merge
Revises: be14_retention_merge, be22_backend_merge
Create Date: 2026-12-20 17:20:02.559153

"""
from typing import Sequence, Union



# revision identifiers, used by Alembic.
revision: str = 'be22_final_merge'
down_revision: Union[str, Sequence[str], None] = ('be14_retention_merge', 'be22_backend_merge')
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    pass


def downgrade() -> None:
    """Downgrade schema."""
    pass
