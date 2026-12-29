import { agentsApi, workspacesApi } from "@jkr/sdk";
import { buttonVariants, EmptyState } from "@jkr/ui";
import { AlertCircle, Bot, Plus } from "lucide-react";
import { cookies } from "next/headers";
import Link from "next/link";

import { getServerSession } from "@/lib/session";
import { AgentPromptCreator } from "@/components/agent-prompt-creator";
import { AgentCardList } from "@/components/agent-card-list";

export default async function AgentsPage() {
  const me = await getServerSession();
  const cookieHeader = cookies().toString();
  const workspaces = await workspacesApi.list({ cookieHeader }).catch(() => null);
  if (workspaces === null) {
    return <div className="p-4 sm:p-8"><EmptyState icon={AlertCircle} title="Workspace unavailable" description="Could not load your workspaces. Refresh the page to try again." /></div>;
  }
  const active = workspaces.find(w => w.id === me?.active_workspace_id) ?? workspaces[0];

  if (!active) {
    return (
      <div className="p-4 sm:p-8">
        <EmptyState icon={Bot} title="No workspace yet" description="Create a workspace from the dashboard first." action={<Link href="/app/dashboard" className={buttonVariants({ variant: "default" })}>Open dashboard</Link>} />
      </div>
    );
  }

  const agents = await agentsApi.list(active.id, { cookieHeader }).catch(() => null);
  return (
    <div className="mx-auto max-w-[1440px] space-y-6 p-4 sm:p-6 lg:p-8">
      <header className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
        <div>
          <h1 className="font-display text-3xl font-semibold tracking-tight sm:text-4xl">Your agents</h1>
          <p className="mt-1.5 text-sm text-muted-foreground">Build and test multilingual calling assistants for your business.</p>
        </div>
        <Link href="/app/agents/new" className={buttonVariants({ variant: "default" })}>
          <Plus className="mr-1.5 h-4 w-4" /> Create agent
        </Link>
      </header>

      <AgentPromptCreator workspaceId={active.id} />

      <section className="space-y-4">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <h2 className="font-display text-xl font-semibold">Workspace agents</h2>
          {agents && <span className="text-sm text-muted-foreground tabular-nums">{agents.length} {agents.length === 1 ? "agent" : "agents"}</span>}
        </div>
        {agents === null ? (
          <EmptyState icon={AlertCircle} title="Agent list unavailable" description="Could not load your agents. Refresh the page to try again." />
        ) : agents.length === 0 ? (
          <EmptyState
            icon={Bot}
            title="No agents yet"
            description="Create your first agent, add business knowledge, and open its Test Lab."
            action={<Link href="/app/agents/new" className={buttonVariants({ variant: "outline" })}>Create your first agent</Link>}
          />
        ) : <AgentCardList workspaceId={active.id} initialAgents={agents} />}
      </section>
    </div>
  );
}
