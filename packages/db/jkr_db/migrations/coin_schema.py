"""Frozen SQL for the coin and OTP schema omitted from the initial revisions.

Do not import current ORM models here: fresh installs must remain reproducible
as the models evolve. The existing coin-admin and signed approval routes use
platform-wide, explicitly authorized queries, so this repair preserves their
current access model (ordinary workspace routes filter by workspace_id).
"""
from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

UUID = postgresql.UUID(as_uuid=True)


def _timestamps():
    return [
        sa.Column("id", UUID, primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    ]


def _tenant_columns():
    return [
        *_timestamps(),
        sa.Column("workspace_id", UUID, sa.ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False),
    ]


def _indexes(table: str, *columns: str) -> None:
    existing = {index["name"] for index in sa.inspect(op.get_bind()).get_indexes(table)}
    for col in columns:
        name = f"ix_{table}_{col}"
        if name not in existing:
            op.create_index(name, table, [col])


def _ensure_unique(table: str, name: str, columns: list[str]) -> None:
    inspector = sa.inspect(op.get_bind())
    expected = set(columns)
    # An existing equivalent unique index is sufficient (some older hosted
    # installations created these tables directly from SQLAlchemy metadata).
    for constraint in inspector.get_unique_constraints(table):
        if set(constraint["column_names"]) == expected:
            return
    for index in inspector.get_indexes(table):
        if (
            index.get("unique")
            and set(index["column_names"]) == expected
            and not index.get("dialect_options", {}).get("postgresql_where")
        ):
            return
    op.create_unique_constraint(name, table, columns)


def ensure_legacy_coin_tables() -> None:
    """Create only missing base tables, never overwrite existing balances/rows."""
    inspector = sa.inspect(op.get_bind())
    if not inspector.has_table("coin_wallets"):
        op.create_table(
            "coin_wallets", *_tenant_columns(),
            sa.Column("balance_coins", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("total_recharged_coins", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("total_spent_coins", sa.Integer(), nullable=False, server_default="0"),
        )
    if not inspector.has_table("coin_topup_requests"):
        op.create_table(
            "coin_topup_requests", *_tenant_columns(),
            sa.Column("user_id", UUID, sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
            sa.Column("tier_id", sa.String(64), nullable=False),
            sa.Column("price_inr", sa.Integer(), nullable=False),
            sa.Column("base_coins", sa.Integer(), nullable=False),
            sa.Column("bonus_coins", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("total_coins", sa.Integer(), nullable=False),
            sa.Column("screenshot_path", sa.String(500), nullable=False),
            sa.Column("status", sa.String(32), nullable=False, server_default="pending"),
            sa.Column("admin_notes", sa.Text(), nullable=True),
            sa.Column("reviewed_by", UUID, sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
            sa.Column("reviewed_at", sa.DateTime(timezone=True), nullable=True),
        )
    if not inspector.has_table("coin_transactions"):
        op.create_table(
            "coin_transactions", *_tenant_columns(),
            sa.Column("user_id", UUID, sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
            sa.Column("amount_coins", sa.Integer(), nullable=False),
            sa.Column("transaction_type", sa.String(32), nullable=False),
            sa.Column("reference_id", sa.String(100), nullable=True),
            sa.Column("description", sa.String(255), nullable=False),
            sa.Column("balance_after", sa.Integer(), nullable=False),
        )

    _indexes("coin_wallets", "workspace_id")
    _indexes("coin_topup_requests", "workspace_id", "user_id", "status")
    _indexes("coin_transactions", "workspace_id", "transaction_type", "reference_id")
    _ensure_unique("coin_wallets", "uq_coin_wallets_workspace_id", ["workspace_id"])


def ensure_coin_transaction_idempotency() -> None:
    _ensure_unique(
        "coin_transactions", "uq_coin_tx_ws_type_ref",
        ["workspace_id", "transaction_type", "reference_id"],
    )


def ensure_approval_columns() -> None:
    columns = {c["name"] for c in sa.inspect(op.get_bind()).get_columns("coin_topup_requests")}
    additions = [
        sa.Column("request_code", sa.String(32), nullable=True),
        sa.Column("utr_reference", sa.String(64), nullable=True),
        sa.Column("approved_via", sa.String(32), nullable=True),
        sa.Column("notification_status", sa.String(32), server_default="pending", nullable=False),
        sa.Column("notify_error", sa.Text(), nullable=True),
        sa.Column("whatsapp_message_sid", sa.String(100), nullable=True),
    ]
    for col in additions:
        if col.name not in columns:
            op.add_column("coin_topup_requests", col)

    # Preserve already assigned codes. Legacy requests can share the same
    # six-hex UUID prefix (birthday collisions); choose a deterministic
    # eight-hex alternative only for the conflicting unassigned rows.
    op.execute("""
        DO $$
        DECLARE r record; candidate text; attempt integer;
        BEGIN
            FOR r IN SELECT id FROM coin_topup_requests
                WHERE request_code IS NULL ORDER BY id
            LOOP
                candidate := 'TP-' || upper(substr(replace(r.id::text, '-', ''), 1, 6));
                attempt := 0;
                WHILE EXISTS (SELECT 1 FROM coin_topup_requests WHERE request_code = candidate)
                LOOP
                    attempt := attempt + 1;
                    candidate := 'TP-' || upper(substr(md5(r.id::text || ':' || attempt::text), 1, 8));
                END LOOP;
                UPDATE coin_topup_requests SET request_code = candidate WHERE id = r.id;
            END LOOP;
        END $$;
    """)
    op.alter_column("coin_topup_requests", "request_code", nullable=False)
    _ensure_unique("coin_topup_requests", "uq_coin_topup_request_code", ["request_code"])
    _indexes("coin_topup_requests", "request_code")


def ensure_email_verification_codes() -> None:
    if not sa.inspect(op.get_bind()).has_table("email_verification_codes"):
        op.create_table(
            "email_verification_codes", *_timestamps(),
            sa.Column("email", sa.String(320), nullable=False),
            sa.Column("purpose", sa.String(32), nullable=False),
            sa.Column("code_hash", sa.String(128), nullable=False),
            sa.Column("attempts", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("consumed_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("metadata_json", sa.Text(), nullable=True),
        )
    _indexes("email_verification_codes", "email")


def ensure_application_grants() -> None:
    # Earlier RLS/app-role migration grants defaults for tables created by its
    # owner; a managed database may run the repair with a different owner.
    op.execute("""
        DO $$
        BEGIN
            IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'jkr_app') THEN
                GRANT SELECT, INSERT, UPDATE, DELETE ON
                    coin_wallets, coin_topup_requests, coin_transactions, email_verification_codes
                TO jkr_app;
            END IF;
        END $$;
    """)
