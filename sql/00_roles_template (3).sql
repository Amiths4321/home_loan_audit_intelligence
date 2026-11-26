-- Run after `alembic upgrade head`, as DBA/schema owner.
-- Assumes the application schema is `public`.
-- Runtime can read/write application tables but cannot alter schema.
GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO heronidp_runtime;
GRANT USAGE, SELECT, UPDATE ON ALL SEQUENCES IN SCHEMA public TO heronidp_runtime;

GRANT SELECT ON ALL TABLES IN SCHEMA public TO heronidp_readonly;
GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO heronidp_readonly;

-- Future objects created by migrator should inherit these grants.
ALTER DEFAULT PRIVILEGES FOR ROLE heronidp_migrator IN SCHEMA public
    GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO heronidp_runtime;
ALTER DEFAULT PRIVILEGES FOR ROLE heronidp_migrator IN SCHEMA public
    GRANT USAGE, SELECT, UPDATE ON SEQUENCES TO heronidp_runtime;
ALTER DEFAULT PRIVILEGES FOR ROLE heronidp_migrator IN SCHEMA public
    GRANT SELECT ON TABLES TO heronidp_readonly;
ALTER DEFAULT PRIVILEGES FOR ROLE heronidp_migrator IN SCHEMA public
    GRANT USAGE, SELECT ON SEQUENCES TO heronidp_readonly;
