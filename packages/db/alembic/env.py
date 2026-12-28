from __future__ import annotations

import logging
import os
from logging.config import fileConfig

from alembic import context
from dotenv import load_dotenv
from sqlalchemy import engine_from_config, pool
from sqlalchemy.exc import SQLAlchemyError

load_dotenv(os.path.join(os.path.dirname(__file__), "..", "..", "..", ".env"))

from jkr_db.base import Base  # noqa: E402
from jkr_db.migration_config import (  # noqa: E402
    migration_connection,
    migration_connect_failure,
    runtime_target_differs,
)
from jkr_db.models import *  # noqa: E402,F403 populates Base.metadata

config = context.config

if config.config_file_name is not None:
    fileConfig(config.config_file_name)

target_metadata = Base.metadata

# Migrations run DDL (CREATE TABLE/POLICY/ROLE) and must use the superuser
# role, never the RLS-enforced application role — see docs/DECISIONS/0004.
migration = migration_connection(os.environ)
logger = logging.getLogger("alembic.env")
logger.info("PostgreSQL migration target: %s", migration.description)
try:
    if runtime_target_differs(migration, os.environ):
        logger.warning(
            "Migration URL endpoint differs from DATABASE_URL. Direct/pooled or "
            "internal/external endpoints may differ; confirm both target the same existing database."
        )
except RuntimeError:
    logger.warning("DATABASE_URL is not a valid PostgreSQL URL; verify the runtime connection privately.")
config.set_main_option("sqlalchemy.url", migration.alembic_url)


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
        connect_args={"connect_timeout": 5},
    )

    try:
        try:
            connection = connectable.connect()
        except (SQLAlchemyError, OSError) as exc:
            raise RuntimeError(migration_connect_failure(migration, exc)) from None
        with connection:
            context.configure(connection=connection, target_metadata=target_metadata)
            with context.begin_transaction():
                context.run_migrations()
    finally:
        connectable.dispose()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()

