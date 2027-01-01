"use client";

import { type AgentDetail, type AgentVersionDetail } from "@jkr/contracts";
import { Badge, Button, Input } from "@jkr/ui";
import {
  Check,
  Copy,
  MessageSquare,
  PhoneCall,
  Sparkles,
  X,
} from "lucide-react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import * as React from "react";

import { AgentSummaryCards } from "./agent-summary-cards";
import { BackButton } from "./back-button";

const TABS = [
  { label: "Overview", segment: "" },
  { label: "Business", segment: "business" },
  { label: "Incoming Calls", segment: "incoming" },
  { label: "Persona", segment: "persona" },
  { label: "Voice", segment: "voice" },
  { label: "Versions", segment: "versions" },
  { label: "Knowledge", segment: "knowledge" },
  { label: "Tools", segment: "tools" },
  { label: "Test Lab", segment: "test" },
];

interface AgentTabsProps {
  agentId: string;
  agentName: string;
  status: string;
  workspaceId?: string;
  agent?: AgentDetail | null;
  version?: AgentVersionDetail | null;
}

export function AgentTabs({
  agentId,
  agentName,
  status,
  agent,
  version,
}: AgentTabsProps) {
  const pathname = usePathname();

  const navigation = React.useRef<HTMLElement>(null);
  React.useEffect(() => {
    const menu = navigation.current;
    const active = menu?.querySelector<HTMLElement>('[aria-current="page"]');
    if (menu && active && menu.scrollWidth > menu.clientWidth) {
      const offset = active.getBoundingClientRect().left - menu.getBoundingClientRect().left;
      menu.scrollLeft += offset - (menu.clientWidth - active.clientWidth) / 2;
    }
  }, [pathname]);

  const base = `/app/agents/${agentId}`;

  // Ask AI modal state
  const [showAiModal, setShowAiModal] = React.useState(false);
  const [aiPrompt, setAiPrompt] = React.useState("");
  const [aiResponse, setAiResponse] = React.useState<string | null>(null);
  const [copied, setCopied] = React.useState(false);

  const handleAskAi = (promptText?: string) => {
    const q = (promptText || aiPrompt).trim().toLowerCase();
    if (!q) return;
    // These are starter examples, not AI-generated or business-verified recommendations.
    const business = agent?.business_identity || "your business";
    if (q.includes("greeting") || q.includes("telugu") || q.includes("welcome")) {
      setAiResponse(`Example Telugu greeting for ${business}:\nనమస్కారం, నేను ${business} తరఫున మాట్లాడుతున్న AI సహాయకుడిని. మీకు ఎలా సహాయపడగలను?\n\nReview the business name and language before using it.`);
    } else if (q.includes("objection") || q.includes("price") || q.includes("cost")) {
      setAiResponse("Acknowledge the caller’s concern. Explain only confirmed prices and terms from your knowledge base. Do not promise discounts, financing, or free services without business approval. Offer a human handoff if needed.");
    } else {
      setAiResponse("Start with short, polite responses, allow the caller to interrupt, and review the agent's business knowledge. Test common questions in the Test Lab before publishing.");
    }
  };

  const copyAiResponse = () => {
    if (!aiResponse) return;
    navigator.clipboard.writeText(aiResponse);
    setCopied(true);
    setTimeout(() => setCopied(false), 2000);
  };

  return (
    <div className="border-b border-border bg-surface px-4 pt-4 sm:px-6 lg:px-8">
      {/* Top Header Row with Name and Quick Test Buttons (Pattern 3) */}
      <div className="mb-4 flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
        <div className="flex min-w-0 flex-wrap items-center gap-2.5">
          <BackButton fallbackHref="/app/agents" label="Agents" />
          <h1 className="min-w-0 break-words font-display text-xl font-bold tracking-tight text-foreground sm:text-2xl">{agentName}</h1>
          <Badge variant={status === "active" ? "success" : "secondary"}>{status}</Badge>
        </div>

        {/* Quick Test Buttons (Pattern 3: Chat, Web Call, Phone Call, Ask AI) */}
        <div className="flex flex-wrap items-center gap-2">
          {/* Chat Test */}
          <Link
            href={`${base}/test#text-simulation` as never}
            className="inline-flex min-h-11 items-center gap-1.5 rounded-xl border border-border/80 bg-surface-raised px-3 py-1.5 text-xs font-semibold text-foreground transition-all duration-150 hover:border-primary hover:bg-surface-raised/80 hover:text-primary"
            title="Open Chat Simulation"
          >
            <MessageSquare className="h-3.5 w-3.5 text-primary" />
            <span>Chat test</span>
          </Link>

          <Link
            href={`${base}/test#live-phone-test` as never}
            className="inline-flex min-h-11 items-center gap-1.5 rounded-xl border border-primary/40 bg-primary/10 px-3 py-1.5 text-xs font-semibold text-primary hover:bg-primary/20"
            title="Open a real phone test"
          >
            <PhoneCall className="h-3.5 w-3.5" />
            <span>Phone test</span>
          </Link>

          {/* Ask AI */}
          <button
            type="button"
            onClick={() => setShowAiModal(true)}
            className="inline-flex min-h-11 items-center gap-1.5 rounded-xl border border-border/80 bg-surface-raised px-3 py-1.5 text-xs font-semibold text-foreground transition-all duration-150 hover:border-primary/60 hover:text-primary"
            title="Open setup tips"
          >
            <Sparkles className="h-3.5 w-3.5 text-primary" />
            <span>Setup tips</span>
          </button>
        </div>
      </div>

      {/* Pattern 1: Compact Assistant Settings Summary Cards */}
      {agent && (
        <div className="mb-2">
          <AgentSummaryCards agent={agent} version={version} />
        </div>
      )}

      {/* Navigation Tabs */}
      <nav ref={navigation} aria-label="Assistant settings" className="flex min-w-0 gap-2 overflow-x-auto overscroll-x-contain">
        {TABS.map((tab) => {
          const href = tab.segment ? `${base}/${tab.segment}` : base;
          const active = pathname === href;
          return (
            <Link
              key={tab.label}
              href={href as never}
              aria-current={active ? "page" : undefined}
              className={`shrink-0 whitespace-nowrap rounded-t-md px-3.5 py-3 text-sm font-medium transition-colors ${
                active
                  ? "border-b-2 border-primary text-primary"
                  : "text-muted-foreground hover:text-foreground"
              }`}
            >
              {tab.label}
            </Link>
          );
        })}
      </nav>

      {/* Modal: Ask AI Copilot */}
      {showAiModal && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/70 p-4 backdrop-blur-sm">
          <div className="w-full max-w-lg rounded-2xl border border-border bg-surface-raised p-6 shadow-2xl">
            <div className="mb-4 flex items-center justify-between">
              <div className="flex items-center gap-2">
                <div className="flex h-9 w-9 items-center justify-center rounded-xl bg-primary/10 text-primary">
                  <Sparkles className="h-5 w-5" />
                </div>
                <div>
                  <h3 className="font-bold text-foreground">Setup tips</h3>
                  <p className="text-xs text-muted-foreground">Starter examples for {agentName}; not AI-generated or verified business facts.</p>
                </div>
              </div>
              <button
                type="button"
                onClick={() => setShowAiModal(false)}
                className="rounded-lg p-1.5 text-muted-foreground hover:bg-muted hover:text-foreground"
              >
                <X className="h-4 w-4" />
              </button>
            </div>

            <div className="space-y-3">
              {/* Quick Prompt Chips */}
              <div className="flex flex-wrap gap-1.5">
                {[
                  "Suggest a warm Telugu greeting",
                  "Tighten objection handling",
                  "Make voice persona more polite",
                ].map((chip) => (
                  <button
                    key={chip}
                    type="button"
                    onClick={() => {
                      setAiPrompt(chip);
                      handleAskAi(chip);
                    }}
                    className="rounded-full border border-border/80 bg-surface px-2.5 py-1 text-[11px] text-muted-foreground transition hover:border-amber-400 hover:text-foreground"
                  >
                    ✨ {chip}
                  </button>
                ))}
              </div>

              <div>
                <Input
                  value={aiPrompt}
                  onChange={(e) => setAiPrompt(e.target.value)}
                  placeholder="Enter a topic: greeting, pricing, or tone"
                  onKeyDown={(e) => {
                    if (e.key === "Enter") handleAskAi();
                  }}
                />
              </div>

              {aiResponse && (
                <div className="relative rounded-xl border border-border/80 bg-surface p-3.5 text-xs">
                  <button
                    type="button"
                    onClick={copyAiResponse}
                    className="absolute right-2.5 top-2.5 flex items-center gap-1 rounded bg-surface-raised px-2 py-1 text-[11px] text-muted-foreground hover:text-foreground"
                    title="Copy to clipboard"
                  >
                    {copied ? <Check className="h-3 w-3 text-emerald-400" /> : <Copy className="h-3 w-3" />}
                    <span>{copied ? "Copied" : "Copy"}</span>
                  </button>
                  <pre className="whitespace-pre-wrap font-sans text-muted-foreground leading-relaxed">
                    {aiResponse}
                  </pre>
                </div>
              )}

              <div className="flex justify-end gap-2 pt-2">
                <Button variant="secondary" onClick={() => setShowAiModal(false)}>
                  Close
                </Button>
                <Button
                  variant="default"
                  onClick={() => handleAskAi()}
                >
                  <Sparkles className="mr-1.5 h-3.5 w-3.5" />
                  Show example
                </Button>
              </div>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
