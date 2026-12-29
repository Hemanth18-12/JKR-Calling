"""Add welcome seconds and one active calling reservation per wallet."""
from alembic import op

revision = "b71c8200ad14"
down_revision = "af410c52bb18"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""
        ALTER TABLE coin_wallets
            ADD COLUMN trial_seconds_remaining integer NOT NULL DEFAULT 0,
            ADD COLUMN reserved_seconds integer NOT NULL DEFAULT 0,
            ADD COLUMN reserved_call_id uuid,
            ADD CONSTRAINT ck_wallet_available CHECK (
                balance_coins >= 0 AND trial_seconds_remaining BETWEEN 0 AND 120
                AND reserved_seconds BETWEEN 0 AND balance_coins + trial_seconds_remaining
                AND (reserved_call_id IS NULL) = (reserved_seconds = 0)
            )
    """)
    op.execute("""
        CREATE UNIQUE INDEX uq_welcome_per_user ON coin_transactions (user_id)
        WHERE transaction_type = 'welcome_trial'
    """)


def downgrade():
    op.execute("DROP INDEX uq_welcome_per_user")
    op.execute("""
        ALTER TABLE coin_wallets DROP CONSTRAINT ck_wallet_available,
            DROP COLUMN trial_seconds_remaining, DROP COLUMN reserved_seconds,
            DROP COLUMN reserved_call_id
    """)
