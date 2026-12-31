import { mayStopCall } from "@/lib/call-test-state";
import { notFound } from "next/navigation";
import { MessageSquareText, PhoneCall, ArrowDownRight } from "lucide-react";

import { LiveRealCallCard } from "@/components/live-real-call-card";
import { TestLabChat } from "@/components/test-lab-chat";
import { getActiveWorkspaceContext } from "@/lib/session";

export default async function AgentTestLabTabPage({ params }: { params: { agentId: string } }) {
  const { me, workspace } = await getActiveWorkspaceContext();
  if (!workspace) notFound();

  return (
    <div className="mx-auto max-w-6xl space-y-6">
      <header>
        <h2 className="font-display text-2xl font-semibold tracking-tight sm:text-3xl">Test Lab</h2>
        <p className="mt-1.5 text-sm text-muted-foreground">Choose how you want to test the agent. A text simulation does not dial a phone number.</p>
      </header>
      <nav aria-label="Test modes" className="grid gap-3 sm:grid-cols-2">
        <a href="#live-phone-test" className="group flex min-w-0 items-start gap-3 rounded-2xl border border-primary/50 bg-primary/5 p-4 transition-colors hover:border-primary">
          <span className="flex h-11 w-11 shrink-0 items-center justify-center rounded-xl bg-primary text-primary-foreground"><PhoneCall className="h-5 w-5" /></span>
          <span className="min-w-0 flex-1">
            <span className="block font-semibold">Live phone test</span>
            <span className="mt-1 block text-xs leading-relaxed text-muted-foreground">Speak on an actual phone call. Uses telephony and AI provider credits.</span>
          </span>
          <ArrowDownRight className="h-4 w-4 shrink-0 text-muted-foreground group-hover:text-primary" />
        </a>
        <a href="#text-simulation" className="group flex min-w-0 items-start gap-3 rounded-2xl border border-border bg-surface p-4 transition-colors hover:border-primary/50">
          <span className="flex h-11 w-11 shrink-0 items-center justify-center rounded-xl bg-surface-raised text-foreground"><MessageSquareText className="h-5 w-5" /></span>
          <span className="min-w-0 flex-1">
            <span className="block font-semibold">Text simulation</span>
            <span className="mt-1 block text-xs leading-relaxed text-muted-foreground">Practice customer replies without dialing a phone. External actions are simulated.</span>
          </span>
          <ArrowDownRight className="h-4 w-4 shrink-0 text-muted-foreground group-hover:text-primary" />
        </a>
      </nav>
      <LiveRealCallCard key={workspace.id} canStop={mayStopCall(workspace.role_key, me?.user.is_platform_super_admin)} workspaceId={workspace.id} agentId={params.agentId} />
      <TestLabChat workspaceId={workspace.id} agentId={params.agentId} />
    </div>
  );
}
