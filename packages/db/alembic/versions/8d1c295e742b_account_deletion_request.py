"""Persist authenticated account deletion requests for operator review."""
from alembic import op
import sqlalchemy as sa

revision = "8d1c295e742b"
down_revision = "b71c8200ad14"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("users", sa.Column("deletion_requested_at", sa.DateTime(timezone=True), nullable=True))


def downgrade():
    op.drop_column("users", "deletion_requested_at")
