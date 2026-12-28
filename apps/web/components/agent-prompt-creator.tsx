"use client";

import { Button, useToast } from "@jkr/ui";
import { Bot, Calendar, Headphones, MessageSquare, PhoneCall, Sparkles, TrendingUp } from "lucide-react";
import { useRouter } from "next/navigation";
import * as React from "react";
import { AGENT_DRAFT_KEY } from "@/lib/agent-draft";

interface AgentPromptCreatorProps {
  workspaceId: string;
}

interface CategoryTemplate {
  id: string;
  label: string;
  icon: React.ComponentType<{ className?: string }>;
  prompt: string;
}

const CATEGORIES: CategoryTemplate[] = [
  {
    id: "lead_qualification",
    label: "Lead Qualification",
    icon: TrendingUp,
    prompt:
      "Create a professional Telugu-English sales qualifier agent for my real estate agency to verify buyer budget, BHK preferences (2BHK / 3BHK), and schedule an in-person site visit.",
  },
  {
    id: "appointments",
    label: "Appointments",
    icon: Calendar,
    prompt:
      "Create a warm, polite receptionist agent for my clinic who speaks in Telugu and English, confirms doctor appointments, handles rescheduling requests, and gives clinic timings.",
  },
  {
    id: "support",
    label: "Customer Support",
    icon: Headphones,
    prompt:
      "Create an empathetic 24/7 customer service voice agent for a retail brand to answer delivery inquiries, explain return policies, and gracefully escalate complex issues to human agents.",
  },
  {
    id: "collections",
    label: "Payment & Collections",
    icon: PhoneCall,
    prompt:
      "Create a courteous finance reminder voice agent to respectfully remind customers about upcoming EMI dues, explain approved payment instructions, and confirm expected payment dates.",
  },
  {
    id: "feedback",
    label: "Feedback & Follow-up",
    icon: MessageSquare,
    prompt:
      "Create a friendly post-service follow-up assistant for an automobile garage to ask customers about their vehicle repair experience, collect rating scores, and log suggestions.",
  },
];

export function AgentPromptCreator({ workspaceId }: AgentPromptCreatorProps) {
  const router = useRouter();
  const { toast } = useToast();

  const [prompt, setPrompt] = React.useState("");
  const [selectedCategory, setSelectedCategory] = React.useState<string | null>(null);

  const charLimit = 1200;

  const handleSelectCategory = (cat: CategoryTemplate) => {
    setSelectedCategory(cat.id);
    setPrompt(cat.prompt);
  };

  const openReview = () => {
    if (prompt.trim()) {
      try {
        // The business prompt should not be copied into URL history or referrer headers.
        sessionStorage.setItem(AGENT_DRAFT_KEY, JSON.stringify({ workspaceId, prompt: prompt.trim(), category: selectedCategory }));
      } catch {
        toast({ title: "Could not open setup", description: "Allow session storage or open the manual form and paste your description there.", variant: "danger" });
        return;
      }
    }
    router.push("/app/agents/new");
  };

  return (
    <div className="rounded-2xl border border-primary/30 bg-surface-raised p-5 shadow-lg transition-all duration-200 hover:border-primary/50 sm:p-6">
      {/* Header */}
      <div className="mb-3">
        <h2 className="text-base font-bold tracking-tight text-foreground sm:text-lg flex items-center gap-2">
          <Sparkles className="h-4 w-4 text-primary" />
          <span>Create a new voice AI assistant</span>
        </h2>
        <p className="text-xs text-muted-foreground sm:text-sm">
          Choose a purpose and describe the assistant. Review your actual business name, language and starter template before creating a draft.
        </p>
      </div>

      {/* Main Textarea */}
      <div className="relative mb-3">
        <textarea
          value={prompt}
          onChange={(e) => {
            setPrompt(e.target.value.slice(0, charLimit));
          }}
          onPaste={(e) => {
            const pastedText = e.clipboardData.getData("text/plain") || e.clipboardData.getData("text");
            if (pastedText) {
              e.preventDefault();
              const target = e.currentTarget;
              const start = target.selectionStart ?? prompt.length;
              const end = target.selectionEnd ?? prompt.length;
              const newText = (prompt.slice(0, start) + pastedText + prompt.slice(end)).slice(0, charLimit);
              setPrompt(newText);
            }
          }}
          aria-label="Describe your voice assistant"
          placeholder="Describe your ideal Voice AI assistant (e.g. A polite bilingual receptionist for my clinic who can qualify patient inquiries and confirm appointment slots in Telugu and English)..."
          rows={4}
          maxLength={charLimit}
          className="w-full resize-none rounded-xl border border-border/80 bg-surface p-4 text-sm text-foreground placeholder:text-muted-foreground/60 focus:border-primary focus:outline-none focus:ring-1 focus:ring-primary shadow-inner select-text"
        />
        {/* Character Counter */}
        <div className="absolute bottom-3 right-4 font-mono text-[11px] text-muted-foreground">
          {prompt.length}/{charLimit}
        </div>
      </div>

      {/* Quick Use Case Category Buttons */}
      <div className="mb-4">
        <p className="mb-2 text-xs font-semibold text-muted-foreground uppercase tracking-wider">
          Choose from Use Case Categories:
        </p>
        <div className="flex flex-wrap gap-2">
          {CATEGORIES.map((cat) => {
            const Icon = cat.icon;
            const isSelected = selectedCategory === cat.id;

            return (
              <button
                key={cat.id}
                type="button"
                onClick={() => handleSelectCategory(cat)}
                className={`flex items-center gap-1.5 rounded-lg border px-3 py-1.5 text-xs font-medium transition-all duration-150 ${
                  isSelected
                    ? "border-primary bg-primary/15 text-primary shadow-sm"
                    : "border-border/80 bg-surface text-muted-foreground hover:border-border hover:bg-surface/80 hover:text-foreground"
                }`}
              >
                <Icon className={`h-3.5 w-3.5 ${isSelected ? "text-primary" : "text-muted-foreground"}`} />
                <span>{cat.label}</span>
              </button>
            );
          })}
        </div>
      </div>

      {/* Actions Strip */}
      <div className="flex flex-col-reverse items-center justify-between gap-3 sm:flex-row">
        <button
          type="button"
          onClick={() => { try { sessionStorage.removeItem(AGENT_DRAFT_KEY); } catch { /* manual form still works */ } router.push("/app/agents/new"); }}
          className="text-xs text-muted-foreground hover:text-primary transition-colors underline-offset-4 hover:underline"
        >
          Start with a blank form
        </button>

        <Button
          type="button"
          onClick={openReview}
          disabled={!prompt.trim()}
          variant="default"
          className="w-full sm:w-auto font-bold px-6"
        >
          <Bot className="mr-1.5 h-4 w-4" />
          Review assistant setup
        </Button>
      </div>
    </div>
  );
}
