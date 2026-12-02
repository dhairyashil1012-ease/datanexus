from logging.config import fileConfig
import os
import sys

from alembic import context
from sqlalchemy import engine_from_config, pool, text

# Add backend directory to sys.path
sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))

from app.core.config import get_settings
from app.db.base import Base

# Ensure all models across both schemas and handoff are loaded into Base.metadata
import app.auth.models  # noqa: F401
import app.annotation.models  # noqa: F401
import app.curation.db.models  # noqa: F401
import app.handoff.models  # noqa: F401
import app.project.models  # noqa: F401

config = context.config
if config.config_file_name is not None:
    fileConfig(config.config_file_name)

settings = get_settings()
config.set_main_option("sqlalchemy.url", settings.database_url)

target_metadata = Base.metadata


def ensure_schemas(connection):
    """Ensure that the dual schemas exist before executing migrations."""
    if not str(connection.engine.url).startswith("sqlite"):
        connection.execute(text("CREATE SCHEMA IF NOT EXISTS curation;"))
        connection.execute(text("CREATE SCHEMA IF NOT EXISTS annotation;"))


def get_url() -> str:
    url = os.environ.get("DATABASE_URL") or get_settings().database_url
    return url


def run_migrations_offline() -> None:
    url = get_url()
    context.configure(
        url=url,
        target_metadata=target_metadata,
        literal_binds=True,
        include_schemas=True,
        version_table_schema="public" if not url.startswith("sqlite") else None,
        dialect_opts={"paramstyle": "named"},
    )
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    configuration = config.get_section(config.config_ini_section) or {}
    url = get_url()
    configuration["sqlalchemy.url"] = url

    connectable = engine_from_config(
        configuration,
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
    )
    with connectable.connect() as connection:
        print("ALEMBIC CONNECTED TO:", connection.engine.url)
        ensure_schemas(connection)
        connection.commit()
        is_sqlite = str(connection.engine.url).startswith("sqlite")
        context.configure(
            connection=connection,
            target_metadata=target_metadata,
            include_schemas=True,
            version_table_schema="public" if not is_sqlite else None,
        )
        with context.begin_transaction():
            context.run_migrations()
        connection.commit()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
