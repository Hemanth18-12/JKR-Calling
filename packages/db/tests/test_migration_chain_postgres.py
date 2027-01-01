"""Run against an explicitly supplied disposable PostgreSQL admin server.

Each test creates its own randomly named database and drops only that database.
No configured application database is modified.
"""
from __future__ import annotations

import os
import subprocess
import sys
import uuid
from pathlib import Path

import pytest
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session

from jkr_db.base import Base
import jkr_db.models  # noqa: F401
from jkr_db.models.tenancy import Organization, Workspace

ROOT = Path(__file__).resolve().parents[3]


@pytest.fixture
def migrated_db():
    admin_url = os.environ.get("JKR_TEST_MIGRATION_ADMIN_URL")
    if not admin_url:
        pytest.skip("Set JKR_TEST_MIGRATION_ADMIN_URL to a disposable PostgreSQL admin server")
    db_name = "jkr_migration_test_" + uuid.uuid4().hex
    admin = create_engine(admin_url, isolation_level="AUTOCOMMIT")
    with admin.connect() as conn:
        conn.execute(text(f'CREATE DATABASE "{db_name}"'))
    url = make_url(admin_url).set(database=db_name).render_as_string(hide_password=False)
    engine = create_engine(url)

    def alembic(*args):
        subprocess.run(
            [sys.executable, "-m", "alembic", "-c", str(ROOT / "packages/db/alembic.ini"), *args],
            cwd=ROOT, env={**os.environ, "MIGRATIONS_DATABASE_URL_SYNC": url}, check=True, capture_output=True, text=True,
        )

    try:
        yield engine, alembic
    finally:
        engine.dispose()
        with admin.connect() as conn:
            conn.execute(text(f'DROP DATABASE "{db_name}" WITH (FORCE)'))
        admin.dispose()


def _assert_schema(engine):
    inspector = inspect(engine)
    assert set(Base.metadata.tables) <= set(inspector.get_table_names())
    for name, table in Base.metadata.tables.items():
        assert set(table.columns.keys()) <= {c["name"] for c in inspector.get_columns(name)}, name
    assert any(
        set(c["column_names"]) == {"workspace_id", "transaction_type", "reference_id"}
        for c in inspector.get_unique_constraints("coin_transactions")
    )
    with engine.connect() as conn:
        assert conn.scalar(text("SELECT has_table_privilege('jkr_app', 'email_verification_codes', 'INSERT')"))
        assert conn.scalar(text("SELECT has_table_privilege('jkr_app', 'coin_wallets', 'SELECT')"))


def test_fresh_database_upgrade_and_repeat(migrated_db):
    engine, alembic = migrated_db
    alembic("upgrade", "head")
    _assert_schema(engine)
    alembic("upgrade", "head")
    _assert_schema(engine)


def test_legacy_rows_survive_upgrade_and_colliding_codes_are_backfilled(migrated_db):
    engine, alembic = migrated_db
    alembic("upgrade", "e2a48cf1d092")
    with Session(engine) as session, session.begin():
        organization = Organization(name="Migration test")
        # Seed the historical schema without referencing newer ORM columns.
        user_id = uuid.uuid4()
        session.execute(text("""
            INSERT INTO users (id, email, full_name, is_platform_super_admin, is_active)
            VALUES (:id, 'migration@example.invalid', 'Migration test', false, true)
        """), {"id": user_id})
        session.add(organization)
        session.flush()
        workspace = Workspace(organization_id=organization.id, name="Migration test", slug="migration-test")
        session.add(workspace)
        session.flush()
        session.execute(text("INSERT INTO coin_wallets(workspace_id,balance_coins) VALUES (:ws,73)"), {"ws": workspace.id})
        for suffix in ("000000000001", "000000000002"):
            session.execute(text("""
                INSERT INTO coin_topup_requests
                (id,workspace_id,user_id,tier_id,price_inr,base_coins,total_coins,screenshot_path)
                VALUES (:id,:ws,:user,'test',100,10,10,'test')
            """), {"id": uuid.UUID("aabbcc00-0000-0000-0000-" + suffix), "ws": workspace.id, "user": user_id})
    alembic("upgrade", "head")
    _assert_schema(engine)
    with engine.connect() as conn:
        assert conn.scalar(text("SELECT balance_coins FROM coin_wallets")) == 73
        codes = conn.execute(text("SELECT request_code FROM coin_topup_requests ORDER BY id")).scalars().all()
        assert len(set(codes)) == 2
        assert codes[0] == "TP-AABBCC"
        assert all(4 <= len(c.removeprefix("TP-")) <= 8 for c in codes)


def test_already_stamped_database_repairs_missing_tables(migrated_db):
    engine, alembic = migrated_db
    alembic("upgrade", "head")
    with engine.begin() as conn:
        # Emulate a historical deployment that stamped head but lacked the
        # missing baseline tables. This database is generated solely for this test.
        conn.execute(text("DROP TABLE email_verification_codes, coin_wallets, coin_topup_requests, coin_transactions"))
        conn.execute(text("ALTER TABLE users DROP COLUMN deletion_requested_at"))
        conn.execute(text("UPDATE alembic_version SET version_num = 'f3b8901ad47e'"))
    alembic("upgrade", "head")
    _assert_schema(engine)


def test_directory_upgrade_without_superuser(migrated_db):
    """Managed PostgreSQL owners cannot SET a custom parameter in function DDL."""
    from alembic.migration import MigrationContext
    from alembic.operations import Operations
    from alembic.script import ScriptDirectory

    engine, alembic = migrated_db
    alembic("upgrade", "7bc612ae9031")
    scripts = ScriptDirectory(str(ROOT / "packages/db/alembic"))
    owner = "directory_owner_" + uuid.uuid4().hex
    with engine.connect() as conn:  # Roll back the role and DDL together.
        conn.execute(text(f"CREATE ROLE {owner} NOSUPERUSER NOBYPASSRLS"))
        conn.execute(text(f"GRANT CREATE ON SCHEMA public TO {owner}"))
        conn.execute(text(f"GRANT REFERENCES ON workspaces, agents TO {owner}"))
        conn.execute(text(f"SET LOCAL ROLE {owner}"))
        with Operations.context(MigrationContext.configure(conn)):
            scripts.get_revision("21c47d8a1f32").module.upgrade()
        conn.execute(text("SET LOCAL ROLE jkr_app"))
        assert not conn.execute(text("SELECT * FROM incoming_candidates(ARRAY['missing'])")).all()
        assert not conn.scalar(text("SELECT current_setting('app.current_workspace_id', true)"))
