#!/bin/sh
# Runs once, on first initialisation of the PostgreSQL data directory.
# Creates the least-privilege roles. Passwords come from the container environment
# (HERON_MIGRATOR_PASSWORD, HERON_APP_PASSWORD) and are stored as SCRAM-SHA-256 verifiers.
set -eu
: "${HERON_MIGRATOR_PASSWORD:?HERON_MIGRATOR_PASSWORD is required}"
: "${HERON_APP_PASSWORD:?HERON_APP_PASSWORD is required}"

psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname "$POSTGRES_DB" \
     -v mig_pw="$HERON_MIGRATOR_PASSWORD" -v app_pw="$HERON_APP_PASSWORD" <<'SQL'
SET password_encryption = 'scram-sha-256';
CREATE ROLE heron_migrator LOGIN PASSWORD :'mig_pw' NOSUPERUSER NOCREATEDB NOCREATEROLE;
CREATE ROLE heron_app      LOGIN PASSWORD :'app_pw' NOSUPERUSER NOCREATEDB NOCREATEROLE;
ALTER DATABASE heronidp OWNER TO heron_migrator;
ALTER SCHEMA public OWNER TO heron_migrator;
REVOKE ALL ON DATABASE heronidp FROM PUBLIC;
REVOKE CREATE ON SCHEMA public FROM PUBLIC;
GRANT CONNECT ON DATABASE heronidp TO heron_app;
GRANT USAGE ON SCHEMA public TO heron_app;
ALTER DEFAULT PRIVILEGES FOR ROLE heron_migrator IN SCHEMA public
    GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO heron_app;
ALTER DEFAULT PRIVILEGES FOR ROLE heron_migrator IN SCHEMA public
    GRANT USAGE, SELECT ON SEQUENCES TO heron_app;
SQL
