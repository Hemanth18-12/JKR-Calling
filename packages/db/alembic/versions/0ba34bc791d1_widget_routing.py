"""Resolve opaque public widget IDs without granting access to tenant records."""
from alembic import op

revision = "0ba34bc791d1"
down_revision = "8d1c295e742b"
branch_labels = None
depends_on = None


def upgrade():
    # Two FK-backed directories. A deleted source removes its mapping, and
    # the application must recheck lifecycle and ownership after routing.
    for kind, source, condition in (
        ("agent", "agents", "status = 'active' AND published_version_id IS NOT NULL"),
        ("session", "call_sessions", """direction = 'inbound' AND state @> '{"web_widget_session": true}'"""),
    ):
        table = f"widget_{kind}_routes"
        op.execute(f"""
            CREATE TABLE IF NOT EXISTS public.{table} (
                id uuid PRIMARY KEY REFERENCES public.{source}(id) ON DELETE CASCADE,
                workspace_id uuid NOT NULL REFERENCES public.workspaces(id) ON DELETE CASCADE
            )
        """)
        op.execute(f"REVOKE ALL ON public.{table} FROM PUBLIC, jkr_app")
        op.execute(f"GRANT SELECT ON public.{table} TO jkr_app")
        op.execute(f"ALTER TABLE public.{table} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE public.{table} FORCE ROW LEVEL SECURITY")
        op.execute(f"DROP POLICY IF EXISTS exact_lookup ON public.{table}")
        op.execute(f"DROP POLICY IF EXISTS maintain_routes ON public.{table}")
        op.execute(f"""
            CREATE POLICY exact_lookup ON public.{table} FOR SELECT TO jkr_app
            USING (id = NULLIF(current_setting('app.widget_{kind}_id', true), '')::uuid)
        """)
        op.execute(f"""
            CREATE POLICY maintain_routes ON public.{table} TO CURRENT_USER
            USING (workspace_id = NULLIF(current_setting('app.current_workspace_id', true), '')::uuid)
        """)
        op.execute(f"""
            CREATE OR REPLACE FUNCTION public.refresh_{table}() RETURNS trigger
            LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog AS $$
            BEGIN
                DELETE FROM public.{table} WHERE id = NEW.id AND workspace_id = NEW.workspace_id;
                INSERT INTO public.{table}(id, workspace_id)
                    SELECT id, workspace_id FROM public.{source}
                    WHERE id = NEW.id AND workspace_id = NEW.workspace_id AND {condition};
                RETURN NULL;
            END;
            $$
        """)
        op.execute(f"REVOKE ALL ON FUNCTION public.refresh_{table}() FROM PUBLIC, jkr_app")
        op.execute(f"DROP TRIGGER IF EXISTS refresh_{table} ON public.{source}")
        events = "INSERT OR UPDATE OF published_version_id, status" if kind == "agent" else "INSERT"
        when = "" if kind == "agent" else """WHEN (NEW.state @> '{"web_widget_session": true}')"""
        op.execute(f"""
            CREATE TRIGGER refresh_{table} AFTER {events} ON public.{source}
            FOR EACH ROW {when} EXECUTE FUNCTION public.refresh_{table}()
        """)
        # The migration owner may itself be subject to FORCE RLS.
        op.execute(f"""
            DO $$
            DECLARE ws uuid;
            BEGIN
                FOR ws IN SELECT id FROM public.workspaces LOOP
                    PERFORM set_config('app.current_workspace_id', ws::text, true);
                    INSERT INTO public.{table} (id, workspace_id)
                        SELECT id, workspace_id FROM public.{source}
                        WHERE workspace_id = ws AND {condition} ON CONFLICT DO NOTHING;
                END LOOP;
                PERFORM set_config('app.current_workspace_id', '', true);
            END;
            $$
        """)


def downgrade():
    for kind, source in (("agent", "agents"), ("session", "call_sessions")):
        table = f"widget_{kind}_routes"
        op.execute(f"DROP TRIGGER refresh_{table} ON public.{source}")
        op.execute(f"DROP FUNCTION public.refresh_{table}()")
        op.execute(f"DROP TABLE public.{table}")
