from logging.config import fileConfig
from sqlalchemy import engine_from_config
from sqlalchemy import pool
from sqlalchemy.engine import make_url
from alembic import context

config = context.config

if config.config_file_name is not None:
    fileConfig(config.config_file_name)

# Deliberately None: this project uses raw SQL migrations (op.execute), not
# SQLAlchemy ORM models -- there is no metadata object to autogenerate from,
# and that's intentional, not an unfinished setup.
target_metadata = None


def migration_url():
    url = make_url(config.get_main_option("sqlalchemy.url"))
    # SQLAlchemy 2.1 defaults to psycopg 3 for bare PostgreSQL URLs.
    # This migration image ships psycopg2; leave explicit dialects intact.
    if url.drivername in {"postgresql", "postgres"}:
        return url.set(drivername="postgresql+psycopg2")
    return url


def run_migrations_offline() -> None:
    url = migration_url()
    context.configure(
        url=url,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
    )
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    section = config.get_section(config.config_ini_section, {})
    section["sqlalchemy.url"] = migration_url()
    connectable = engine_from_config(
        section,
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
    )
    with connectable.connect() as connection:
        context.configure(connection=connection, target_metadata=target_metadata)
        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
