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
from jkr_db.migrations.coin_schema import ensure_legacy_coin_tables, ensure_approval_columns


# revision identifiers, used by Alembic.
revision: str = 'f3b8901ad47e'
down_revision: Union[str, None] = 'c1f9b3a7d2e4'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    ensure_legacy_coin_tables()
    ensure_approval_columns()


def downgrade() -> None:
    op.drop_index('ix_coin_topup_requests_request_code', table_name='coin_topup_requests')
    if any(c["name"] == "uq_coin_topup_request_code" for c in sa.inspect(op.get_bind()).get_unique_constraints("coin_topup_requests")):
        op.drop_constraint('uq_coin_topup_request_code', 'coin_topup_requests', type_='unique')
    op.drop_column('coin_topup_requests', 'whatsapp_message_sid')
    op.drop_column('coin_topup_requests', 'notify_error')
    op.drop_column('coin_topup_requests', 'notification_status')
    op.drop_column('coin_topup_requests', 'approved_via')
    op.drop_column('coin_topup_requests', 'utr_reference')
    op.drop_column('coin_topup_requests', 'request_code')
