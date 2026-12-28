"""Deployment migration configuration without live credentials or database writes."""

from configparser import ConfigParser

import pytest
from sqlalchemy.engine import make_url

from jkr_db.migration_config import (
    migration_connect_failure,
    migration_connection,
    runtime_target_differs,
)


@pytest.mark.parametrize(
    ("env", "source", "host"),
    [
        (
            {
                "MIGRATIONS_DATABASE_URL_SYNC": "postgres://admin:secret@ddl.example/db",
                "DATABASE_URL_SYNC": "postgres://app:secret@sync.example/db",
                "DATABASE_URL": "postgres://app:secret@runtime.example/db",
            },
            "MIGRATIONS_DATABASE_URL_SYNC",
            "ddl.example",
        ),
        (
            {
                "DATABASE_URL_SYNC": "postgres://app:secret@sync.example/db",
                "DATABASE_URL": "postgres://app:secret@runtime.example/db",
            },
            "DATABASE_URL_SYNC",
            "sync.example",
        ),
        ({"DATABASE_URL": "postgres://app:secret@runtime.example/db"}, "DATABASE_URL", "runtime.example"),
        ({}, "local default", "localhost"),
    ],
)
def test_migration_url_precedence(env, source, host):
    result = migration_connection(env)
    assert result.source == source
    assert result.url.host == host
    assert result.url.drivername == "postgresql+psycopg"
    assert "secret" not in repr(result)
    assert "secret" not in result.description


@pytest.mark.parametrize("env", [{"APP_ENV": "production"}, {"RENDER": "true"}])
def test_production_never_falls_back_to_local_default(env):
    with pytest.raises(RuntimeError, match="No PostgreSQL migration URL"):
        migration_connection(env)


def test_invalid_override_never_redirects_migration():
    with pytest.raises(RuntimeError, match="MIGRATIONS_DATABASE_URL_SYNC") as exc:
        migration_connection({
            "MIGRATIONS_DATABASE_URL_SYNC": "not-a-url-with-secret",
            "DATABASE_URL": "postgresql://admin:secret@runtime.example/db",
        })
    assert "secret" not in str(exc.value)


def test_percent_encoded_password_and_ssl_survive_alembic_interpolation():
    result = migration_connection({
        "DATABASE_URL": "postgresql+asyncpg://admin:one%25two%40three%2Fssl%3Dtrue@db.example/data?ssl=require&application_name=jk%25r"
    })
    config = ConfigParser()
    config.add_section("alembic")
    config.set("alembic", "sqlalchemy.url", result.alembic_url)
    final_url = make_url(config.get("alembic", "sqlalchemy.url"))
    assert final_url.password == "one%two@three/ssl=true"
    assert final_url.query == {"sslmode": "require", "application_name": "jk%r"}


def test_disagreeing_ssl_options_are_rejected():
    with pytest.raises(RuntimeError, match="conflicting ssl and sslmode"):
        migration_connection({"DATABASE_URL": "postgresql://db/db?ssl=require&sslmode=disable"})


def test_runtime_difference_warns_but_does_not_switch():
    env = {
        "MIGRATIONS_DATABASE_URL_SYNC": "postgres://admin:secret@old.internal/db",
        "DATABASE_URL": "postgres://app:other@working.example/db",
    }
    result = migration_connection(env)
    assert runtime_target_differs(result, env)
    assert result.url.host == "old.internal"


def test_same_endpoint_can_use_separate_roles():
    env = {
        "MIGRATIONS_DATABASE_URL_SYNC": "postgres://admin:secret@db.example/db",
        "DATABASE_URL": "postgresql+asyncpg://app:other@db.example:5432/db",
    }
    assert not runtime_target_differs(migration_connection(env), env)


def test_dns_diagnostic_exposes_source_and_host_but_not_raw_error_or_password():
    result = migration_connection({
        "MIGRATIONS_DATABASE_URL_SYNC": "postgresql://admin:secret-key@stale.internal/db?application_name=also-secret",
    })
    message = migration_connect_failure(
        result, RuntimeError("failed to resolve host: raw-secret-data"),
    )
    assert "MIGRATIONS_DATABASE_URL_SYNC" in message
    assert "stale.internal" in message
    assert "Hostname could not be resolved" in message
    assert "Deployment stopped" in message
    assert "secret" not in message
    assert "admin" not in message
