"""Retention deletion result tracking."""

from alembic import op

revision = "be_retention_results"
down_revision = "be11_gap_state"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        CREATE TABLE public.package_deletion_reports (
            attempt_id uuid PRIMARY KEY,
            package_id uuid NOT NULL
                REFERENCES public.packages(id),
            result text NOT NULL
                CONSTRAINT chk_package_deletion_report_result
                CHECK (result IN ('deleted', 'failed')),
            reported_at timestamptz NOT NULL DEFAULT now()
        )
    """)

    op.execute("""
        CREATE FUNCTION public.report_package_deletion(
            p_package_id uuid,
            p_attempt_id uuid,
            p_result text
        )
        RETURNS text
        LANGUAGE plpgsql
        SECURITY DEFINER
        SET search_path = pg_catalog, pg_temp
        AS $$
        DECLARE
            current_status text;
            pending_since timestamptz;
            previous_package uuid;
            previous_result text;
        BEGIN
            IF p_result IS NULL
                OR p_result NOT IN ('deleted', 'failed')
                OR p_attempt_id IS NULL
                OR p_package_id IS NULL THEN
                RAISE EXCEPTION 'Invalid deletion report';
            END IF;

            SELECT deletion_status, pending_deletion_at
            INTO current_status, pending_since
            FROM public.packages
            WHERE id = p_package_id
            FOR UPDATE;

            IF NOT FOUND THEN
                RAISE EXCEPTION 'Package not found';
            END IF;

            SELECT package_id, result
            INTO previous_package, previous_result
            FROM public.package_deletion_reports
            WHERE attempt_id = p_attempt_id;

            IF FOUND THEN
                IF previous_package <> p_package_id
                    OR previous_result <> p_result THEN
                    RAISE EXCEPTION 'Conflicting deletion report';
                END IF;

                RETURN current_status;
            END IF;

            IF current_status <> 'pending_deletion' THEN
                RAISE EXCEPTION 'Package is not pending deletion';
            END IF;

            IF pending_since IS NULL
                OR clock_timestamp() <
                    pending_since + interval '15 minutes' THEN
                RAISE EXCEPTION 'Deletion grace period has not elapsed';
            END IF;

            INSERT INTO public.package_deletion_reports (
                attempt_id, package_id, result
            )
            VALUES (
                p_attempt_id, p_package_id, p_result
            );

            UPDATE public.packages
            SET deletion_attempts = deletion_attempts + 1,
                deletion_status = CASE
                    WHEN p_result = 'deleted' THEN 'deleted'
                    ELSE 'pending_deletion'
                END,
                deleted_at = CASE
                    WHEN p_result = 'deleted' THEN now()
                    ELSE NULL
                END
            WHERE id = p_package_id
            RETURNING deletion_status INTO current_status;

            RETURN current_status;
        END;
        $$
    """)

    op.execute("""
        REVOKE ALL ON FUNCTION
        public.report_package_deletion(uuid, uuid, text)
        FROM PUBLIC
    """)


def downgrade() -> None:
    op.execute("""
        DO $$
        BEGIN
            IF EXISTS (
                SELECT 1
                FROM public.package_deletion_reports
            ) THEN
                RAISE EXCEPTION 'Deletion reports exist';
            END IF;
        END;
        $$
    """)

    op.execute("""
        DROP FUNCTION
        public.report_package_deletion(uuid, uuid, text)
    """)

    op.drop_table("package_deletion_reports")
