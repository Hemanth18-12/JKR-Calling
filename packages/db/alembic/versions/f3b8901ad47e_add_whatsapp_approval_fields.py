"""add whatsapp approval fields to coin topup requests

Revision ID: f3b8901ad47e
Revises: c1f9b3a7d2e4
Create Date: 2026-10-21 15:00:00.000000

1. Adds request_code column (unique short human-friendly code like TP-4821)
2. Adds utr_reference for transaction payment tracking
3. Adds approved_via ('whatsapp' vs 'admin_portal')
4. Adds notification_status ('pending', 'sent', 'failed') and notify_error
5. Adds whatsapp_message_sid for Twilio/Meta audit tracking
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'f3b8901ad47e'
down_revision: Union[str, None] = 'c1f9b3a7d2e4'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # 1. Add request_code (nullable first for safe backfill)
    op.add_column(
        'coin_topup_requests',
        sa.Column('request_code', sa.String(32), nullable=True)
    )

    # 2. Add other tracking columns
    op.add_column(
        'coin_topup_requests',
        sa.Column('utr_reference', sa.String(64), nullable=True)
    )
    op.add_column(
        'coin_topup_requests',
        sa.Column('approved_via', sa.String(32), nullable=True)
    )
    op.add_column(
        'coin_topup_requests',
        sa.Column('notification_status', sa.String(32), server_default='pending', nullable=False)
    )
    op.add_column(
        'coin_topup_requests',
        sa.Column('notify_error', sa.Text(), nullable=True)
    )
    op.add_column(
        'coin_topup_requests',
        sa.Column('whatsapp_message_sid', sa.String(100), nullable=True)
    )

    # 3. Backfill existing records with a deterministic unique request_code
    op.execute(
        "UPDATE coin_topup_requests SET request_code = 'TP-' || UPPER(SUBSTRING(REPLACE(id::text, '-', ''), 1, 6)) WHERE request_code IS NULL;"
    )

    # 4. Enforce NOT NULL and add UNIQUE constraint & index on request_code
    op.alter_column('coin_topup_requests', 'request_code', nullable=False)
    op.create_unique_constraint('uq_coin_topup_request_code', 'coin_topup_requests', ['request_code'])
    op.create_index('ix_coin_topup_requests_request_code', 'coin_topup_requests', ['request_code'])


def downgrade() -> None:
    op.drop_index('ix_coin_topup_requests_request_code', table_name='coin_topup_requests')
    op.drop_constraint('uq_coin_topup_request_code', 'coin_topup_requests', type_='unique')
    op.drop_column('coin_topup_requests', 'whatsapp_message_sid')
    op.drop_column('coin_topup_requests', 'notify_error')
    op.drop_column('coin_topup_requests', 'notification_status')
    op.drop_column('coin_topup_requests', 'approved_via')
    op.drop_column('coin_topup_requests', 'utr_reference')
    op.drop_column('coin_topup_requests', 'request_code')
