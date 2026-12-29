"use client";

import { LANGUAGE_OPTIONS, type AgentOut } from "@jkr/contracts";
import { Badge, buttonVariants, Card, CardContent } from "@jkr/ui";
import { ArrowRight, Bot, Edit2, Globe, Headphones, Trash2 } from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import * as React from "react";

import { DeleteAgentDialog } from "./delete-agent-dialog";
import { EditAgentDialog } from "./edit-agent-dialog";

const STATUS_VARIANT: Record<string, "success" | "secondary" | "warning"> = {
  active: "success", draft: "secondary", archived: "warning",
};

export function AgentCardList({ workspaceId, initialAgents }: { workspaceId: string; initialAgents: AgentOut[] }) {
  const router = useRouter();
  const [agents, setAgents] = React.useState(initialAgents);
  const [editingAgent, setEditingAgent] = React.useState<AgentOut | null>(null);
  const [deletingAgent, setDeletingAgent] = React.useState<AgentOut | null>(null);
  React.useEffect(() => { setAgents(initialAgents); }, [initialAgents]);

  return (
    <>
      <div className="grid gap-4 md:grid-cols-2 xl:grid-cols-3">
        {agents.map(agent => {
          const language = LANGUAGE_OPTIONS.find(option => option.value === agent.primary_language || option.code === agent.primary_language)?.label ?? agent.primary_language;
          return (
            <Card key={agent.id} className="min-w-0 rounded-2xl border-border bg-surface shadow-none transition-colors hover:border-primary/40">
              <CardContent className="flex h-full flex-col p-4 sm:p-5">
                <div className="flex items-start gap-3">
                  <span className="flex h-12 w-12 shrink-0 items-center justify-center rounded-2xl bg-primary/10 text-primary"><Bot className="h-6 w-6" /></span>
                  <div className="min-w-0 flex-1">
                    <Link href={`/app/agents/${agent.id}`} className="block break-words font-display text-lg font-semibold tracking-tight hover:underline">{agent.name}</Link>
                    <p className="mt-1 line-clamp-2 text-sm leading-snug text-muted-foreground">{agent.business_identity || "Business identity not set"}</p>
                  </div>
                  <Badge variant={STATUS_VARIANT[agent.status] ?? "secondary"} className="shrink-0 capitalize">{agent.status}</Badge>
                </div>
                <div className="mt-4 flex flex-wrap gap-2">
                  <span className="inline-flex items-center gap-1.5 rounded-full border border-border bg-surface-raised px-2.5 py-1 text-xs"><Globe className="h-3.5 w-3.5 text-muted-foreground" />{language}</span>
                  <span className="inline-flex items-center gap-1.5 rounded-full border border-border px-2.5 py-1 text-xs text-muted-foreground">{agent.published_version_id ? "Published version" : "No published version"}</span>
                </div>
                {agent.description && <p className="mt-3 line-clamp-2 text-sm leading-relaxed text-muted-foreground">{agent.description}</p>}
                <div className="mt-4 flex flex-wrap items-center gap-2 border-t border-border pt-4">
                  <Link href={`/app/agents/${agent.id}/test`} className={buttonVariants({ size: "sm", variant: "default", className: "min-h-10 gap-1.5" })}>
                    <Headphones className="h-4 w-4" /> Test Lab
                  </Link>
                  <Link href={`/app/agents/${agent.id}`} className={buttonVariants({ size: "sm", variant: "outline", className: "min-h-10 gap-1.5" })}>
                    Configure <ArrowRight className="h-3.5 w-3.5" />
                  </Link>
                  <span className="flex flex-1 justify-end gap-1">
                    <button type="button" onClick={() => setEditingAgent(agent)} aria-label={`Edit ${agent.name}`} title="Edit agent" className="flex h-10 w-10 items-center justify-center rounded-lg text-muted-foreground hover:bg-surface-raised hover:text-foreground"><Edit2 className="h-4 w-4" /></button>
                    <button type="button" onClick={() => setDeletingAgent(agent)} aria-label={`Delete ${agent.name}`} title="Delete agent" className="flex h-10 w-10 items-center justify-center rounded-lg text-muted-foreground hover:bg-danger/10 hover:text-danger"><Trash2 className="h-4 w-4" /></button>
                  </span>
                </div>
              </CardContent>
            </Card>
          );
        })}
      </div>
      {editingAgent && (
        <EditAgentDialog workspaceId={workspaceId} agent={editingAgent} isOpen={true} onClose={() => setEditingAgent(null)} onUpdated={() => router.refresh()} />
      )}
      {deletingAgent && (
        <DeleteAgentDialog workspaceId={workspaceId} agentId={deletingAgent.id} agentName={deletingAgent.name} isOpen={true} onClose={() => setDeletingAgent(null)} onDeleted={() => { setAgents(prev => prev.filter(agent => agent.id !== deletingAgent.id)); router.refresh(); }} />
      )}
    </>
  );
}
