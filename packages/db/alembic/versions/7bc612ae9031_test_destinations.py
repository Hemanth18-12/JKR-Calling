"""Durable workspace Test Lab grants and single-use challenges."""
from alembic import op

revision = "7bc612ae9031"
down_revision = "0ba34bc791d1"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""
        CREATE TABLE IF NOT EXISTS test_destinations (
            id uuid PRIMARY KEY,
            workspace_id uuid NOT NULL REFERENCES workspaces(id) ON DELETE CASCADE,
            phone varchar(16) NOT NULL CHECK (phone ~ '^[+][1-9][0-9]{6,14}$'),
            state varchar(12) NOT NULL CHECK (state IN ('pending','verified','failed')),
            requester uuid NOT NULL,
            digest varchar(64),
            expires_at timestamptz,
            attempts integer NOT NULL DEFAULT 0 CHECK (attempts BETWEEN 0 AND 5),
            verified_at timestamptz,
            created_at timestamptz NOT NULL DEFAULT now(),
            updated_at timestamptz NOT NULL DEFAULT now(),
            UNIQUE (workspace_id, phone),
            CHECK ((state = 'verified') = (verified_at IS NOT NULL)),
            CHECK ((state = 'pending') = (digest IS NOT NULL AND expires_at IS NOT NULL))
        )
    """)
    op.execute("ALTER TABLE test_destinations ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE test_destinations FORCE ROW LEVEL SECURITY")
    op.execute("DROP POLICY IF EXISTS test_destinations_tenant ON test_destinations")
    op.execute("""
        CREATE POLICY test_destinations_tenant ON test_destinations
        USING (workspace_id = NULLIF(current_setting('app.current_workspace_id', true), '')::uuid)
        WITH CHECK (workspace_id = NULLIF(current_setting('app.current_workspace_id', true), '')::uuid)
    """)
    op.execute("REVOKE ALL ON test_destinations FROM PUBLIC, jkr_app")
    op.execute("GRANT SELECT, INSERT, UPDATE, DELETE ON test_destinations TO jkr_app")


def downgrade():
    op.drop_table("test_destinations")
