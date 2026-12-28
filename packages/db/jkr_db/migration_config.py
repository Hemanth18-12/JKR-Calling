"""Migration connection selection, normalization and redacted diagnostics."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field

from sqlalchemy.engine import URL, make_url
from sqlalchemy.exc import ArgumentError

_MIGRATION_KEYS = ("MIGRATIONS_DATABASE_URL_SYNC", "DATABASE_URL_SYNC", "DATABASE_URL")
_LOCAL_DEFAULT = "postgresql+psycopg://jkr:jkr_local_dev@localhost:55432/jkr_ai_calling"


@dataclass(frozen=True)
class MigrationConnection:
    source: str
    url: URL = field(repr=False)

    @property
    def target(self) -> tuple[str | None, int, str | None]:
        """Comparison only. Direct and pooled endpoints can legitimately differ."""
        return self.url.host, self.url.port or 5432, self.url.database

    @property
    def description(self) -> str:
        host, port, database = self.target
        # Don't serialize URL, its username, or any query parameters.
        return f"{self.source}: host={host or '(default)'} port={port} database={database or '(default)'}"

    @property
    def alembic_url(self) -> str:
        # Alembic uses ConfigParser interpolation; %XX URL escapes must survive it.
        return self.url.render_as_string(hide_password=False).replace("%", "%%")


def migration_connection(environ: Mapping[str, str]) -> MigrationConnection:
    source = next((key for key in _MIGRATION_KEYS if key in environ), None)
    if source is None:
        if environ.get("APP_ENV", "").lower() == "production" or environ.get("RENDER") == "true":
            raise RuntimeError("No PostgreSQL migration URL is configured. Set MIGRATIONS_DATABASE_URL_SYNC or DATABASE_URL.")
        source, raw_url = "local default", _LOCAL_DEFAULT
    else:
        raw_url = environ[source]
    try:
        url = make_url(raw_url)
    except (ArgumentError, ValueError):
        raise RuntimeError(f"{source} is not a valid PostgreSQL URL. Check the configured value privately.") from None
    if url.drivername not in {"postgres", "postgresql", "postgresql+asyncpg", "postgresql+psycopg"}:
        raise RuntimeError(f"{source} must be a PostgreSQL URL using psycopg or asyncpg.")
    url = url.set(drivername="postgresql+psycopg")
    # Change the parameter, never replace 'ssl=' inside a password or another value.
    if "ssl" in url.query:
        query = dict(url.query)
        if "sslmode" in query and query["sslmode"] != query["ssl"]:
            raise RuntimeError(f"{source} has conflicting ssl and sslmode options.")
        query["sslmode"] = query.pop("ssl")
        url = url.set(query=query)
    return MigrationConnection(source=source, url=url)


def runtime_target_differs(connection: MigrationConnection, environ: Mapping[str, str]) -> bool:
    """Warn only: same database can use distinct private/public or pooler endpoints."""
    if connection.source == "DATABASE_URL" or "DATABASE_URL" not in environ:
        return False
    runtime = migration_connection({"DATABASE_URL": environ["DATABASE_URL"]})
    return runtime.target != connection.target


def migration_connect_failure(connection: MigrationConnection, exc: Exception) -> str:
    """Classify driver errors without printing credentials, driver messages or SQL."""
    original = getattr(exc, "orig", exc)
    error = str(original).lower()  # classification only; never returned/logged
    sqlstate = getattr(original, "sqlstate", None)
    if any(token in error for token in ("failed to resolve host", "could not translate host", "name or service not known", "getaddrinfo")):
        hint = (
            "Hostname could not be resolved. Verify the selected environment variable against the existing "
            "PostgreSQL database's current connection URL. Render internal hostnames require the same "
            "account and region; otherwise use the database's actual external URL with TLS. "
            "Do not guess a hostname or create a replacement database."
        )
    elif sqlstate == "28P01" or "password authentication failed" in error:
        hint = "PostgreSQL authentication failed. Verify the selected migration credentials privately."
    elif "ssl" in error or "certificate" in error:
        hint = "TLS connection failed. Check the PostgreSQL provider's documented sslmode and certificate settings."
    elif "timeout" in error or "connection refused" in error:
        hint = "PostgreSQL could not be reached. Check service status, network rules, region and connection endpoint."
    else:
        hint = "Check that the migration role has access to the intended existing PostgreSQL database."
    return (
        f"PostgreSQL migration connection failed ({type(original).__name__}) using {connection.description}. "
        f"{hint} Deployment stopped; migrations were not skipped or redirected."
    )
