"""Private agent routing settings and a narrow, indexed public-name lookup."""
from alembic import op

revision = "21c47d8a1f32"
down_revision = "7bc612ae9031"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""
        CREATE TABLE IF NOT EXISTS public.incoming_agents (
            workspace_id uuid NOT NULL REFERENCES public.workspaces(id) ON DELETE CASCADE,
            agent_id uuid NOT NULL REFERENCES public.agents(id) ON DELETE CASCADE,
            settings jsonb NOT NULL,
            search_keys text[] NOT NULL,
            PRIMARY KEY (workspace_id, agent_id)
        )
    """)
    op.execute("CREATE INDEX IF NOT EXISTS incoming_search ON public.incoming_agents USING gin (search_keys)")
    op.execute("ALTER TABLE public.incoming_agents ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE public.incoming_agents FORCE ROW LEVEL SECURITY")
    op.execute("DROP POLICY IF EXISTS incoming_tenant ON public.incoming_agents")
    op.execute("""
        CREATE POLICY incoming_tenant ON public.incoming_agents
        USING (workspace_id = NULLIF(current_setting('app.current_workspace_id', true), '')::uuid)
        WITH CHECK (workspace_id = NULLIF(current_setting('app.current_workspace_id', true), '')::uuid)
    """)
    op.execute("REVOKE ALL ON public.incoming_agents FROM PUBLIC, jkr_app")
    op.execute("GRANT SELECT, INSERT, UPDATE ON public.incoming_agents TO jkr_app")
    # Only the migration owner can read public directory candidates across workspaces.
    op.execute("DROP POLICY IF EXISTS incoming_lookup ON public.incoming_agents")
    op.execute("""
        CREATE POLICY incoming_lookup ON public.incoming_agents FOR SELECT TO CURRENT_USER
        USING (settings @> '{"enabled": true,"mode":"shared"}')
    """)
    op.execute("""
        CREATE OR REPLACE FUNCTION public.incoming_candidates(keys text[])
        RETURNS TABLE(workspace_id uuid, agent_id uuid, name text, aliases jsonb)
        LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog
        AS $$
        DECLARE
            item record;
            scanned int := 0;
            caller_scope text := current_setting('app.current_workspace_id', true);
        BEGIN
            IF cardinality(keys) NOT BETWEEN 1 AND 600 THEN RETURN; END IF;
            -- Managed owners cannot put custom settings in CREATE FUNCTION.
            -- Use transaction-local scope and restore it on every normal exit.
            PERFORM set_config('app.current_workspace_id', '', true);
            FOR item IN
                SELECT ia.* FROM public.incoming_agents ia
                WHERE ia.settings @> '{"enabled": true,"mode":"shared"}'
                  AND ia.search_keys && keys
                LIMIT 65
            LOOP
                scanned := scanned + 1;
                IF scanned > 64 THEN
                    -- A partial result cannot safely establish uniqueness.
                    RETURN QUERY SELECT NULL::uuid, NULL::uuid, NULL::text, NULL::jsonb;
                    EXIT;
                END IF;
                -- Check lifecycle in the candidate's own scope, including for
                -- migration owners subject to FORCE RLS.
                PERFORM set_config('app.current_workspace_id', item.workspace_id::text, true);
                IF EXISTS (
                    SELECT 1 FROM public.agents a
                    JOIN public.agent_versions v ON v.id = a.published_version_id
                      AND v.agent_id = a.id AND v.workspace_id = a.workspace_id
                    WHERE a.id = item.agent_id AND a.workspace_id = item.workspace_id
                      AND a.status = 'active' AND v.status = 'published'
                ) THEN
                    RETURN QUERY SELECT item.workspace_id, item.agent_id,
                        item.settings->>'name', item.settings->'aliases';
                END IF;
            END LOOP;
            PERFORM set_config('app.current_workspace_id', coalesce(caller_scope, ''), true);
        END
        $$
    """)
    op.execute("REVOKE ALL ON FUNCTION public.incoming_candidates(text[]) FROM PUBLIC")
    op.execute("GRANT EXECUTE ON FUNCTION public.incoming_candidates(text[]) TO jkr_app")


def downgrade():
    op.execute("DROP FUNCTION public.incoming_candidates(text[])")
    op.drop_table("incoming_agents")
