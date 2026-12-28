"""Repair missing coin and email verification schema on already-deployed databases.

Revision ID: af410c52bb18
Revises: f3b8901ad47e
"""
from jkr_db.migrations.coin_schema import (
    ensure_application_grants,
    ensure_approval_columns,
    ensure_coin_transaction_idempotency,
    ensure_email_verification_codes,
    ensure_legacy_coin_tables,
)

revision = "af410c52bb18"
down_revision = "f3b8901ad47e"
branch_labels = None
depends_on = None


def upgrade() -> None:
    ensure_legacy_coin_tables()
    ensure_coin_transaction_idempotency()
    ensure_approval_columns()
    ensure_email_verification_codes()
    ensure_application_grants()


def downgrade() -> None:
    # This is an additive repair of schema that already belongs to the
    # application. Do not drop potentially pre-existing payment/OTP data.
    pass
