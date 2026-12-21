-- Least-privilege database roles for HeronIDP. Run once as a superuser.
-- Replace the placeholder passwords with values from your secret manager.
--
--   heron_migrator : owns the schema; used ONLY by deploy-time migrations
--                    (alembic upgrade head) and the app's additive schema setup.
--   heron_app      : runtime role for the API, worker and UI. No DDL on tables it
--                    does not own, not a superuser, cannot create databases/roles.
--
-- Schema is created by `alembic upgrade head` (heronidp-migrate service), run as
-- heron_migrator. In production the app runs no DDL, so the API, worker and UI
-- connect as heron_app.

CREATE ROLE heron_migrator LOGIN PASSWORD 'CHANGE_ME_MIGRATOR' NOSUPERUSER NOCREATEDB NOCREATEROLE;
CREATE ROLE heron_app      LOGIN PASSWORD 'CHANGE_ME_APP'      NOSUPERUSER NOCREATEDB NOCREATEROLE;

-- Run the next block connected to the heronidp database.
ALTER DATABASE heronidp OWNER TO heron_migrator;
REVOKE ALL ON DATABASE heronidp FROM PUBLIC;
GRANT CONNECT ON DATABASE heronidp TO heron_app;

GRANT USAGE ON SCHEMA public TO heron_app;
ALTER DEFAULT PRIVILEGES FOR ROLE heron_migrator IN SCHEMA public
    GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO heron_app;
ALTER DEFAULT PRIVILEGES FOR ROLE heron_migrator IN SCHEMA public
    GRANT USAGE, SELECT ON SEQUENCES TO heron_app;
GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO heron_app;
GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO heron_app;
