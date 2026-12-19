BEGIN;

DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM pg_roles
        WHERE rolname = 'skillforge_retention_owner'
    ) THEN
        CREATE ROLE skillforge_retention_owner
            NOLOGIN NOSUPERUSER NOCREATEDB
            NOCREATEROLE NOREPLICATION NOBYPASSRLS;
    END IF;
END;
$$;

GRANT USAGE ON SCHEMA public
TO skillforge_retention_owner;

GRANT SELECT (
    id, deletion_status, pending_deletion_at,
    deletion_attempts, deleted_at
)
ON public.packages
TO skillforge_retention_owner;

GRANT UPDATE (
    deletion_status, deletion_attempts, deleted_at
)
ON public.packages
TO skillforge_retention_owner;

GRANT SELECT, INSERT
ON public.package_deletion_reports
TO skillforge_retention_owner;

GRANT CREATE ON SCHEMA public
TO skillforge_retention_owner;

ALTER FUNCTION
    public.report_package_deletion(uuid, uuid, text)
OWNER TO skillforge_retention_owner;

REVOKE CREATE ON SCHEMA public
FROM skillforge_retention_owner;

REVOKE ALL ON FUNCTION
    public.report_package_deletion(uuid, uuid, text)
FROM PUBLIC;

REVOKE ALL ON TABLE
    public.package_deletion_reports
FROM PUBLIC, skillforge_package_retention;

GRANT USAGE ON SCHEMA public
TO skillforge_package_retention;

GRANT EXECUTE ON FUNCTION
    public.report_package_deletion(uuid, uuid, text)
TO skillforge_package_retention;

GRANT SELECT (retention_hold)
ON public.skills
TO skillforge_package_retention;

COMMIT;
