"""BE-11: DE-02 embedding provenance and unit vectors."""

from alembic import op

revision = "be11_embedding_version"
down_revision = "be11_public_skill_names"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        ALTER TABLE public.skill_registry_embeddings
        ADD COLUMN embedding_version TEXT
    """)

    op.execute("""
        UPDATE public.skill_registry_embeddings
        SET embedding_version = 'legacy-unverified'
        WHERE embedding_version IS NULL
    """)

    op.execute("""
        ALTER TABLE public.skill_registry_embeddings
        ALTER COLUMN embedding_version SET NOT NULL
    """)

    op.execute("""
        ALTER TABLE public.skill_registry_embeddings
        ADD CONSTRAINT ck_registry_embedding_version
        CHECK (btrim(embedding_version) <> '')
    """)

    op.execute("""
        ALTER TABLE public.skill_registry_embeddings
        ADD CONSTRAINT ck_registry_embedding_unit_norm
        CHECK (abs(vector_norm(embedding) - 1) < 0.001)
    """)


def downgrade() -> None:
    op.execute("""
        ALTER TABLE public.skill_registry_embeddings
        DROP CONSTRAINT ck_registry_embedding_unit_norm,
        DROP CONSTRAINT ck_registry_embedding_version,
        DROP COLUMN embedding_version
    """)
