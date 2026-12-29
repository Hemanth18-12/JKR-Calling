import { LANGUAGE_OPTIONS, type AgentDetail, type AgentVersionDetail } from "@jkr/contracts";
import { Globe, Layers3, MessageSquareText, Volume2 } from "lucide-react";

export function AgentSummaryCards({ agent, version }: { agent: AgentDetail; version?: AgentVersionDetail | null }) {
  const voice = version?.voice_persona;
  const languageLabel = LANGUAGE_OPTIONS.find(option => option.value === agent.primary_language || option.code === agent.primary_language)?.label ?? agent.primary_language;
  const voiceLabel = voice ? `${voice.provider.replace(/_/g, " ")} · ${voice.voice_id}` : "Not configured";
  const cards = [
    {
      title: "Primary language", icon: Globe, value: languageLabel,
      detail: version?.code_switching_behavior ? `Switching: ${version.code_switching_behavior}` : "Language preference",
    },
    {
      title: "Voice preference", icon: Volume2, value: voiceLabel,
      detail: voice ? `${voice.speaking_speed}× speaking speed` : "Choose a voice in Voice settings",
    },
    {
      title: "Response length", icon: MessageSquareText,
      value: version?.response_length?.replace(/_/g, " ") || "Not configured",
      detail: version?.conversation_policy?.max_response_sentences != null
        ? `Up to ${version.conversation_policy.max_response_sentences} sentences` : "Review persona and policy",
    },
    {
      title: "Latest saved version", icon: Layers3,
      value: version ? `Version ${version.version_number}` : "Not available",
      detail: version && agent.published_version_id === version.id ? "Published" : agent.published_version_id ? "Another version is published" : "Not published",
    },
  ];

  return (
    <section aria-label="Saved assistant settings" className="grid grid-cols-2 gap-2 pb-4 sm:gap-3 lg:grid-cols-4">
      {cards.map(({ title, icon: Icon, value, detail }) => (
        <div key={title} className="min-w-0 rounded-xl border border-border bg-surface-raised/50 p-3">
          <div className="flex items-center gap-1.5 text-xs font-medium leading-snug text-muted-foreground">
            <Icon className="h-4 w-4 shrink-0 text-primary" />
            <span>{title}</span>
          </div>
          <p className="mt-2 break-words text-sm font-semibold capitalize leading-snug">{value}</p>
          <p className="mt-1 break-words text-xs leading-snug text-muted-foreground">{detail}</p>
        </div>
      ))}
    </section>
  );
}
