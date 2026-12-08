"""BE-11: Unique published skill names."""

from alembic import op

revision = "be11_public_skill_names"
down_revision = "be11_registry_search"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        CREATE UNIQUE INDEX uq_skills_public_name
        ON skills (name)
        WHERE is_public IS TRUE
    """)


def downgrade() -> None:
    op.execute("DROP INDEX uq_skills_public_name")
