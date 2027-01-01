"""One-use shared-number routing tickets. No caller number or speech is stored."""
from alembic import op

revision = "4bc39a338add"
down_revision = "21c47d8a1f32"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""
        CREATE TABLE IF NOT EXISTS public.reception_tickets (
            fingerprint text PRIMARY KEY,
            created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
            data jsonb NOT NULL
        )
    """)
    op.execute("ALTER TABLE public.reception_tickets ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE public.reception_tickets FORCE ROW LEVEL SECURITY")
    op.execute("DROP POLICY IF EXISTS ticket_scope ON public.reception_tickets")
    op.execute("""
        CREATE POLICY ticket_scope ON public.reception_tickets
        USING (fingerprint = current_setting('app.reception_ticket', true))
        WITH CHECK (fingerprint = current_setting('app.reception_ticket', true))
    """)
    op.execute("REVOKE ALL ON public.reception_tickets FROM PUBLIC, jkr_app")
    op.execute("GRANT SELECT, INSERT, UPDATE(data) ON public.reception_tickets TO jkr_app")


def downgrade():
    op.execute("DROP TABLE public.reception_tickets")
