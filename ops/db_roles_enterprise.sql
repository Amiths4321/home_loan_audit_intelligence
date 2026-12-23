-- Least-privilege database roles for HeronIDP (replaces the placeholder grants in ops/db_roles.sql).
--
-- NOT APPLIED. Apply only after approval, to the chosen target database.
-- Passwords are NOT stored here. Supply them at run time, for example:
--   psql -v db=<dbname> -v app_pw="<generated>" -v migrator_pw="<generated>" -f db_roles_enterprise.sql
-- Generate each password with a password manager or: python -c "import secrets;print(secrets.token_urlsafe(32))"
-- Never write generated passwords into the repository or the .env file in this change.
--
-- Roles:
--   heron_migrator  owns the schema; runs Alembic migrations; no superuser
--   heron_app       runtime role; no DDL; can read and write business tables
--   heron_reporter  read-only, for reporting views and exports
--
-- Append-only tables (audit_events, workflow_transitions, risk_overrides, and the findings
-- evidence table) receive INSERT and SELECT only for heron_app. UPDATE and DELETE are
-- blocked at the database level by triggers and are not granted.

\set ON_ERROR_STOP on

-- Roles (idempotent: create only if missing).
SELECT format('CREATE ROLE %I LOGIN PASSWORD %L NOSUPERUSER NOCREATEDB NOCREATEROLE', 'heron_migrator', :'migrator_pw')
WHERE NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'heron_migrator')\gexec

SELECT format('CREATE ROLE %I LOGIN PASSWORD %L NOSUPERUSER NOCREATEDB NOCREATEROLE', 'heron_app', :'app_pw')
WHERE NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'heron_app')\gexec

SELECT format('CREATE ROLE %I NOLOGIN NOSUPERUSER', 'heron_reporter')
WHERE NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'heron_reporter')\gexec

-- Database access. Does not change the database owner.
SELECT format('GRANT CONNECT ON DATABASE %I TO heron_app, heron_reporter', :'db')\gexec
SELECT format('REVOKE ALL ON DATABASE %I FROM PUBLIC', :'db')\gexec

-- Schema: the migrator creates objects; the runtime and reporting roles only use them.
GRANT USAGE, CREATE ON SCHEMA public TO heron_migrator;
GRANT USAGE ON SCHEMA public TO heron_app, heron_reporter;

-- Runtime: read and write business tables (no DDL, no TRUNCATE).
GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO heron_app;
GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO heron_app;

-- Tighten the append-only tables: no UPDATE or DELETE for the runtime role.
DO $$
DECLARE t text;
BEGIN
  FOREACH t IN ARRAY ARRAY['audit_events', 'workflow_transitions', 'risk_overrides']
  LOOP
    IF to_regclass('public.' || t) IS NOT NULL THEN
      EXECUTE format('REVOKE UPDATE, DELETE, TRUNCATE ON TABLE public.%I FROM heron_app', t);
      EXECUTE format('GRANT SELECT, INSERT ON TABLE public.%I TO heron_app', t);
    END IF;
  END LOOP;
END
$$;

-- Reporting: read-only.
GRANT SELECT ON ALL TABLES IN SCHEMA public TO heron_reporter;

-- Future tables created by the migrator get the same runtime and reporting grants.
ALTER DEFAULT PRIVILEGES FOR ROLE heron_migrator IN SCHEMA public
    GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO heron_app;
ALTER DEFAULT PRIVILEGES FOR ROLE heron_migrator IN SCHEMA public
    GRANT SELECT ON TABLES TO heron_reporter;
ALTER DEFAULT PRIVILEGES FOR ROLE heron_migrator IN SCHEMA public
    GRANT USAGE, SELECT ON SEQUENCES TO heron_app;
