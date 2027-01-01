"use client";

import { CheckCircle2, ArrowRight, Bot, FileText, PhoneCall, Megaphone } from "lucide-react";
import Link from "next/link";


interface SetupChecklistProps {
  agentId?: string;
  hasAgents: boolean;
  hasKnowledge: boolean;
  hasCalls: boolean;
  hasCampaigns: boolean;
}

export function SetupChecklist({
  agentId,
  hasAgents,
  hasKnowledge,
  hasCalls,
  hasCampaigns,
}: SetupChecklistProps) {
  const steps = [
    {
      id: "agent",
      title: "Create an agent",
      description: "Pick an Indian voice persona and greeting",
      completed: hasAgents,
      href: "/app/agents/new",
      icon: Bot,
    },
    {
      id: "knowledge",
      title: "Add knowledge",
      description: "Upload clinic, school, or business FAQs",
      completed: hasKnowledge,
      href: "/app/knowledge/documents",
      icon: FileText,
    },
    {
      id: "test",
      title: "Try Test Lab",
      description: "Try a text simulation or a real phone test",
      completed: hasCalls,
      href: agentId ? `/app/agents/${agentId}/test` : "/app/agents",
      icon: PhoneCall,
    },
    {
      id: "campaign",
      title: "Plan a campaign",
      description: "Choose an agent, contacts and calling hours",
      completed: hasCampaigns,
      href: "/app/campaigns/new",
      icon: Megaphone,
    },
  ];

  const completedCount = steps.filter((s) => s.completed).length;
  const isFullySetup = completedCount === steps.length;

  if (isFullySetup) {
    return null; // Automatically hidden once workspace is fully set up
  }

  return (
    <section aria-label="Workspace setup" className="rounded-2xl border border-border bg-surface p-4 sm:p-6">
      <div className="mb-4 flex items-center justify-between gap-2">
        <h2 className="font-display font-semibold tracking-tight">Workspace setup</h2>
        <span className="text-xs text-muted-foreground">{completedCount} of {steps.length} complete</span>
      </div>
      <ol className="grid gap-2 sm:grid-cols-2 xl:grid-cols-4">
        {steps.map(({ id, title, description, completed, href, icon: Icon }) => (
          <li key={id}>
            <Link href={href as never} className="group flex h-full items-start gap-3 rounded-xl p-3 hover:bg-surface-raised">
              {completed ? <CheckCircle2 className="mt-1 h-5 w-5 shrink-0 text-primary" /> : <Icon className="mt-1 h-5 w-5 shrink-0 text-muted-foreground" />}
              <div>
                <span className="flex items-center gap-1 text-sm font-semibold group-hover:text-primary">{title}
                  {!completed && <ArrowRight className="h-4 w-4" />}</span>
                <p className="mt-1 text-xs leading-5 text-muted-foreground">{completed ? "Completed" : description}</p>
              </div>
            </Link>
          </li>
        ))}
      </ol>
    </section>
  );
}
