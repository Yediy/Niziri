from logging.config import fileConfig
from sqlalchemy import engine_from_config
from sqlalchemy import pool
from alembic import context

config = context.config

# SQLAlchemy 2.1 resolves a bare PostgreSQL DSN to psycopg (v3). The
# migration image ships psycopg2, not psycopg. Make the driver explicit
# while preserving the host, credentials, query parameters, and any
# explicitly selected driver. Escape ConfigParser interpolation.
url = config.get_main_option("sqlalchemy.url")
if url and url.startswith("postgresql://"):
    url = url.replace("postgresql://", "postgresql+psycopg2://", 1)
    config.set_main_option("sqlalchemy.url", url.replace("%", "%%"))

if config.config_file_name is not None:
    fileConfig(config.config_file_name)

# Deliberately None: this project uses raw SQL migrations (op.execute), not
# SQLAlchemy ORM models -- there is no metadata object to autogenerate from,
# and that's intentional, not an unfinished setup.
target_metadata = None


def run_migrations_offline() -> None:
    url = config.get_main_option("sqlalchemy.url")
    context.configure(
        url=url,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
    )
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    connectable = engine_from_config(
        config.get_section(config.config_ini_section, {}),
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
