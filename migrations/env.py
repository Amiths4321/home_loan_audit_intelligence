
from logging.config import fileConfig

from alembic import context
from sqlalchemy import engine_from_config, pool

from config.settings import settings
from src.db.base import Base
import src.db.models  # Register all ORM models with Base.metadata


config = context.config

# Escape percent signs for ConfigParser interpolation.
database_url = settings.database_url.replace("%", "%%")
config.set_main_option("sqlalchemy.url", database_url)

if config.config_file_name is not None:
    fileConfig(config.config_file_name)

target_metadata = Base.metadata

# Tables created by heron_pg.apply_schema() with raw SQL (revision c3d41a7e9b10).
# They are not SQLAlchemy models, so autogenerate must never propose dropping them:
# they hold audit evidence.
RAW_SQL_TABLES = {
    "audit_cases", "field_reviews", "field_assignments", "rule_reviews",
    "workspace_settings", "case_document_versions", "report_followup_items",
    "report_reconciliation", "audit_exceptions", "repayment_reconciliation",
    "report_versions", "manual_findings", "schema_version",
    "extraction_corrections", "audit_rule_versions", "audit_runs", "access_log",
}


def compare_server_default(context, inspected_column, metadata_column,
                           inspected_default, metadata_default, rendered_metadata_default):
    """PostgreSQL json has no equality operator, so JSON defaults cannot be compared
    server-side. They are plain '{}' literals; treat them as equal."""
    from sqlalchemy.types import JSON

    if isinstance(metadata_column.type, JSON):
        return False
    return None  # use Alembic's default comparison


def include_object(obj, name, type_, reflected, compare_to):
    # Raw-SQL tables are never compared. audit_cases is also mapped (AuditCase) so that
    # audit_findings can declare its foreign key; its DDL is still owned by heron_pg.
    if type_ == "table" and name in RAW_SQL_TABLES and (
        compare_to is None or name == "audit_cases"
    ):
        return False
    return True


def run_migrations_offline() -> None:
    """Run migrations without creating a database connection."""
    context.configure(
        url=settings.database_url,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
        compare_type=True,
        compare_server_default=compare_server_default,
        include_object=include_object,
    )

    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    """Run migrations using a live database connection."""
    connectable = engine_from_config(
        config.get_section(config.config_ini_section, {}),
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
    )

    with connectable.connect() as connection:
        context.configure(
            connection=connection,
            target_metadata=target_metadata,
            compare_type=True,
            compare_server_default=compare_server_default,
            transaction_per_migration=True,
            include_object=include_object,
        )

        with context.begin_transaction():
            context.run_migrations()

    connectable.dispose()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
