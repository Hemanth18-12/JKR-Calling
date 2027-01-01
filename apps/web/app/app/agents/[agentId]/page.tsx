import { agentsApi } from "@jkr/sdk";
import { Badge, Card, CardContent, CardDescription, CardHeader, CardTitle } from "@jkr/ui";
import { notFound } from "next/navigation";
import Link from "next/link";
import { Store, BookOpen, Mic, Settings2, MessageSquare, PhoneIncoming, ArrowRight } from "lucide-react";

import { PublishButton } from "@/components/publish-button";
import { AgentOverviewControls } from "@/components/agent-overview-controls";
import { getActiveWorkspaceContext } from "@/lib/session";

export default async function AgentOverviewPage({ params }: { params: { agentId: string } }) {
  const { workspace, cookieHeader } = await getActiveWorkspaceContext();
  if (!workspace) notFound();

  const agent = await agentsApi.get(workspace.id, params.agentId, { cookieHeader });
  const latest = agent.versions[0];

  return (
    <div className="max-w-4xl space-y-6">
      <AgentOverviewControls workspaceId={workspace.id} agent={agent} />

      <Card>
        <CardHeader>
          <CardTitle>Prepare your assistant</CardTitle>
          <CardDescription>Review the real business information and test conversations before publishing. {agent.published_version_id ? "A published version is available; edits may require publishing a new version." : "This assistant has no published version yet."}</CardDescription>
        </CardHeader>
        <CardContent className="grid gap-3 sm:grid-cols-2">
          {[
            { segment: "business", title: "Business profile", note: "Set up services, verified offers and branches", icon: Store },
            { segment: "incoming", title: "Incoming Calls", note: "Choose the number, public name and answering hours", icon: PhoneIncoming },
            { segment: "knowledge", title: "Business knowledge", note: "Products, prices, timings and policies", icon: BookOpen },
            { segment: "persona", title: "Conversation style", note: "Greeting, objective and language", icon: Settings2 },
            { segment: "voice", title: "Voice settings", note: "Review pronunciation and speaking speed", icon: Mic },
            { segment: "test", title: "Test conversations", note: "Text simulation and authorized phone test", icon: MessageSquare },
          ].map(({ segment, title, note, icon: Icon }) => (
            <Link key={segment} href={`/app/agents/${agent.id}/${segment}` as never} className="flex items-center gap-3 rounded-xl border border-border bg-surface-raised/50 p-3 transition-colors hover:border-primary focus-visible:outline-primary">
              <span className="flex h-9 w-9 shrink-0 items-center justify-center rounded-lg bg-primary/10 text-primary"><Icon className="h-4 w-4" /></span>
              <span className="min-w-0 flex-1"><span className="block text-sm font-semibold">{title}</span><span className="block text-xs text-muted-foreground">{note}</span></span>
              <ArrowRight className="h-4 w-4 shrink-0 text-muted-foreground" />
            </Link>
          ))}
        </CardContent>
      </Card>

      <div className="grid gap-4 sm:grid-cols-2">
        <Card>
          <CardHeader className="pb-2">
            <CardDescription>Published version</CardDescription>
          </CardHeader>
          <CardContent className="text-lg">
            {agent.published_version_id ? `v${agent.versions.find((v) => v.id === agent.published_version_id)?.version_number}` : "None"}
          </CardContent>
        </Card>
        <Card>
          <CardHeader className="pb-2">
            <CardDescription>Latest version</CardDescription>
          </CardHeader>
          <CardContent className="flex items-center gap-2 text-lg">
            v{latest?.version_number}
            {latest ? <Badge variant={latest.status === "published" ? "success" : "secondary"}>{latest.status}</Badge> : null}
          </CardContent>
        </Card>
      </div>

      {latest ? (
        <Card>
          <CardHeader>
            <CardTitle>Latest version summary</CardTitle>
            <CardDescription>Edit under Persona / Voice. Publishing locks this version.</CardDescription>
          </CardHeader>
          <CardContent className="space-y-3">
            <div>
              <p className="text-xs font-medium uppercase text-muted-foreground">AI disclosure</p>
              <p className="text-sm">{latest.ai_disclosure_text}</p>
            </div>
            <div>
              <p className="text-xs font-medium uppercase text-muted-foreground">Greeting</p>
              <p className="text-sm">{latest.greeting_text}</p>
            </div>
            {latest.status !== "published" ? (
              <PublishButton workspaceId={workspace.id} agentId={agent.id} versionId={latest.id} />
            ) : null}
          </CardContent>
        </Card>
      ) : null}
    </div>
  );
}
