import type {
  CircuitStatus,
  HttpProbeResult,
  ProviderDiagnosticsReport,
  ProviderHealthCard,
  ProviderHealthStatus,
} from "@jkr/sdk";

export type DiagnosticRecommendation = {
  severity: "critical" | "warning" | "info";
  provider: string;
  issue: string;
  fix: string;
};

export type ProviderStatusBadgeStyle = {
  label: string;
  variant: "success" | "warning" | "danger" | "secondary" | "outline";
  className: string;
};

export const PROVIDER_STATUS_META: Record<ProviderHealthStatus, ProviderStatusBadgeStyle> = {
  configured: {
    label: "Configured",
    variant: "secondary",
    className: "border-sky-500/35 bg-sky-500/10 text-sky-300 font-medium",
  },
  not_tested: {
    label: "Not tested",
    variant: "outline",
    className: "border-border/80 bg-transparent text-muted-foreground",
  },
  healthy: {
    label: "Healthy",
    variant: "success",
    className: "border-emerald-500/35 bg-emerald-500/10 text-emerald-400 font-medium",
  },
  auth_failed: {
    label: "Authentication failed",
    variant: "danger",
    className: "border-rose-500/50 bg-rose-500/15 text-rose-300 font-semibold",
  },
  quota_exhausted: {
    label: "Quota exhausted",
    variant: "danger",
    className: "border-fuchsia-500/45 bg-fuchsia-500/15 text-fuchsia-300 font-semibold",
  },
  rate_limited: {
    label: "Rate limited",
    variant: "warning",
    className: "border-amber-500/45 bg-amber-500/15 text-amber-300 font-medium",
  },
  unavailable: {
    label: "Temporarily unavailable",
    variant: "warning",
    className: "border-orange-500/45 bg-orange-500/15 text-orange-300 font-medium",
  },
  unsupported_language: {
    label: "Unsupported language",
    variant: "outline",
    className: "border-indigo-500/45 bg-indigo-500/15 text-indigo-300 font-medium",
  },
};

export const ALL_PROVIDER_STATUSES: ProviderHealthStatus[] = [
  "healthy",
  "configured",
  "not_tested",
  "auth_failed",
  "quota_exhausted",
  "rate_limited",
  "unavailable",
  "unsupported_language",
];

export function providerStatusBadge(status: string | null | undefined): ProviderStatusBadgeStyle {
  if (status && status in PROVIDER_STATUS_META) {
    return PROVIDER_STATUS_META[status as ProviderHealthStatus];
  }
  return PROVIDER_STATUS_META.not_tested;
}

export function providerStatusLabel(status: string | null | undefined): string {
  return providerStatusBadge(status).label;
}

export type RequiredProviderSlot = {
  id: string;
  label: string;
  category: string;
  primary?: boolean;
  aliases: string[];
  nameMatches: string[];
};

export const REQUIRED_PROVIDER_SLOTS: RequiredProviderSlot[] = [
  {
    id: "sarvam_stt",
    label: "Sarvam STT",
    category: "STT",
    aliases: ["sarvam_stt"],
    nameMatches: ["sarvam stt"],
  },
  {
    id: "sarvam_tts",
    label: "Sarvam TTS (Primary)",
    category: "TTS",
    primary: true,
    aliases: ["sarvam_tts"],
    nameMatches: ["sarvam tts", "sarvam tts (primary)"],
  },
  {
    id: "groq_stt",
    label: "Groq STT",
    category: "STT",
    aliases: ["groq_stt"],
    nameMatches: ["groq stt"],
  },
  {
    id: "groq_llm",
    label: "Groq LLM",
    category: "LLM",
    aliases: ["groq_llm"],
    nameMatches: ["groq llm"],
  },
  {
    id: "cartesia_tts",
    label: "Cartesia TTS",
    category: "TTS",
    aliases: ["cartesia_tts", "cartesia"],
    nameMatches: ["cartesia tts", "cartesia"],
  },
  {
    id: "inworld_stt",
    label: "Inworld STT",
    category: "STT",
    aliases: ["inworld_stt"],
    nameMatches: ["inworld stt"],
  },
  {
    id: "inworld_llm",
    label: "Inworld LLM",
    category: "LLM",
    aliases: ["inworld_llm"],
    nameMatches: ["inworld llm"],
  },
  {
    id: "inworld_tts",
    label: "Inworld TTS",
    category: "TTS",
    aliases: ["inworld_tts"],
    nameMatches: ["inworld tts"],
  },
  {
    id: "openai",
    label: "OpenAI",
    category: "LLM / Speech",
    aliases: ["openai", "openai_llm", "openai_api"],
    nameMatches: ["openai"],
  },
  {
    id: "twilio_voice",
    label: "Twilio Voice",
    category: "Telephony",
    aliases: ["twilio_voice", "twilio"],
    nameMatches: ["twilio voice", "twilio"],
  },
  {
    id: "whatsapp",
    label: "WhatsApp",
    category: "Messaging",
    aliases: ["whatsapp", "twilio_whatsapp"],
    nameMatches: ["whatsapp", "twilio whatsapp"],
  },
  {
    id: "postgresql",
    label: "PostgreSQL",
    category: "Infrastructure",
    aliases: ["postgresql", "postgres", "database", "db"],
    nameMatches: ["postgresql", "postgres", "database"],
  },
  {
    id: "redis",
    label: "Redis",
    category: "Infrastructure",
    aliases: ["redis", "cache"],
    nameMatches: ["redis"],
  },
  {
    id: "render_runtime",
    label: "Render Runtime",
    category: "Runtime",
    aliases: ["render_runtime", "runtime", "render"],
    nameMatches: ["render runtime", "runtime"],
  },
];

export type OrderedProviderEntry = {
  id: string;
  displayName: string;
  primary: boolean;
  reported: boolean;
  card: ProviderHealthCard;
};

export function orderProviderCards(
  providers: Record<string, ProviderHealthCard> | undefined
): OrderedProviderEntry[] {
  if (!providers || Object.keys(providers).length === 0) return [];
  const consumed = new Set<string>();
  const entries = Object.entries(providers);
  const result: OrderedProviderEntry[] = [];

  for (const slot of REQUIRED_PROVIDER_SLOTS) {
    const match = entries.find(([key, card]) => {
      if (consumed.has(key)) return false;
      const keyLower = key.toLowerCase();
      if (slot.aliases.includes(keyLower)) return true;
      const nameLower = (card.name ?? "").trim().toLowerCase();
      return slot.nameMatches.includes(nameLower);
    });

    if (match) {
      const [key, card] = match;
      consumed.add(key);
      const displayName =
        slot.primary && !/primary/i.test(card.name ?? "")
          ? `${card.name || "Sarvam TTS"} (Primary)`
          : card.name || slot.label;
      result.push({
        id: key,
        displayName,
        primary: Boolean(slot.primary),
        reported: true,
        card,
      });
    } else {
      result.push({
        id: slot.id,
        displayName: slot.label,
        primary: Boolean(slot.primary),
        reported: false,
        card: {
          name: slot.label,
          category: slot.category,
          status: "not_tested",
          configured: false,
          verified: false,
          detail: "Not reported by current backend diagnostics snapshot.",
          remediation: null,
        },
      });
    }
  }

  for (const [key, card] of entries) {
    if (consumed.has(key)) continue;
    result.push({
      id: key,
      displayName: card.name || key,
      primary: false,
      reported: true,
      card,
    });
  }

  return result;
}

export function explainTwilioErrorCode(code: string | number | null | undefined): string | null {
  if (code === null || code === undefined || code === "") return null;
  const key = String(code);
  const map: Record<string, string> = {
    "11200": "HTTP retrieval failure on Twilio webhook URL.",
    "11205": "HTTP connection failure reaching backend webhook.",
    "11750": "TwiML response body was empty.",
    "12100": "Invalid TwiML returned by webhook.",
    "21211": "Invalid destination 'To' phone number format.",
    "21214": "Destination number cannot be reached by Twilio.",
    "21608": "Unverified destination number on Twilio trial account.",
    "31920": "Twilio Media Stream WebSocket handshake failed.",
    "31921": "Twilio Media Stream WebSocket closed unexpectedly.",
    "31924": "Twilio Media Stream connection timeout or protocol error.",
    "63007":
      "Twilio could not find a WhatsApp Channel with the specified From address. Verify TWILIO_WHATSAPP_FROM matches an active WhatsApp sender or the Sandbox number (+14155238886) on this Twilio account, and create/approve Content Templates in Twilio Content Template Builder.",
    "63015": "Recipient has not joined the Twilio WhatsApp Sandbox yet.",
    "63016": "Outside 24-hour customer care window; an approved WhatsApp Content Template SID is required.",
    "63018": "WhatsApp rate limit exceeded.",
    "63024": "Invalid WhatsApp recipient phone number.",
    "63032": "WhatsApp message cannot be delivered to this number.",
  };
  return map[key] ?? null;
}

export function formatDiagnosticTimestamp(value: string | null | undefined): string {
  if (!value) return "—";
  const parsed = new Date(value);
  if (Number.isNaN(parsed.getTime())) return value;
  return parsed.toISOString().replace("T", " ").slice(0, 19) + " UTC";
}

export function circuitBadgeVariant(
  keyPresent: boolean,
  circuit?: CircuitStatus,
  probe?: HttpProbeResult
): "success" | "warning" | "danger" | "secondary" {
  if (!keyPresent) return "danger";
  if (probe) {
    if (probe.http_status === 401 || probe.http_status === 402 || probe.http_status === 403) return "danger";
    if (probe.http_status === 429) return "warning";
    if (!probe.ok) return "danger";
  }
  if (circuit && !circuit.available) {
    if (circuit.last_http_status === 429) return "warning";
    return "danger";
  }
  if (probe?.ok) return "success";
  return "secondary";
}

export function circuitStatusLabel(
  keyPresent: boolean,
  circuit?: CircuitStatus,
  probe?: HttpProbeResult
): string {
  if (!keyPresent) return "Missing Key";
  if (probe) {
    if (probe.http_status === 402) return "HTTP 402 (Credits Exhausted)";
    if (probe.http_status === 401) return "HTTP 401 (Invalid Key)";
    if (probe.http_status === 403) return "HTTP 403 (Restricted / Forbidden)";
    if (probe.http_status === 429) return "HTTP 429 (Quota / Rate Limit)";
    if (!probe.ok) return probe.http_status ? `HTTP ${probe.http_status}` : `Error (${probe.error_type ?? "failed"})`;
  }
  if (circuit && !circuit.available) {
    const code = circuit.last_http_status ? `HTTP ${circuit.last_http_status}` : circuit.last_category ?? "error";
    return `Cooldown ${circuit.cooldown_seconds}s (${code})`;
  }
  if (probe?.ok) return `Reachable (${probe.http_status ?? 200})`;
  return "Key Set (Not Probed)";
}

export function buildRecommendations(report: ProviderDiagnosticsReport): DiagnosticRecommendation[] {
  const items: DiagnosticRecommendation[] = [];
  const creds = report.credentials_present;
  const circuits = report.tts_circuits;
  const probes = report.probes;

  // Sarvam AI (Primary)
  if (!creds.sarvam_api_key && !creds.sarvam_tts_api_key) {
    items.push({
      severity: "critical",
      provider: "Sarvam AI",
      issue: "SARVAM_API_KEY and SARVAM_TTS_API_KEY are not set on Render.",
      fix: "Add SARVAM_API_KEY in Render Environment Variables so primary Telugu/Hindi/English STT and TTS can run.",
    });
  } else {
    const sarvamProbe = probes?.sarvam_tts_minimal;
    const sarvamCircuit = circuits.sarvam_tts;
    if (sarvamProbe?.http_status === 402 || sarvamCircuit?.last_http_status === 402) {
      items.push({
        severity: "critical",
        provider: "Sarvam AI (Primary)",
        issue: "Sarvam returned HTTP 402 — prepaid credit pool appears exhausted.",
        fix: "Top up Sarvam credits under Settings -> Billing -> Credits Left (or confirm which API key's org has balance), keeping Sarvam as primary.",
      });
    } else if (
      sarvamProbe?.http_status === 401 ||
      sarvamProbe?.http_status === 403 ||
      sarvamCircuit?.last_http_status === 401 ||
      sarvamCircuit?.last_http_status === 403
    ) {
      items.push({
        severity: "critical",
        provider: "Sarvam AI (Primary)",
        issue: "Sarvam returned HTTP 401/403 — API key rejected.",
        fix: "Verify SARVAM_API_KEY / SARVAM_TTS_API_KEY in Render Environment Variables and redeploy.",
      });
    } else if (sarvamProbe?.http_status === 429 || sarvamCircuit?.last_http_status === 429) {
      items.push({
        severity: "warning",
        provider: "Sarvam AI (Primary)",
        issue: "Sarvam returned HTTP 429 — rate limited.",
        fix: "Wait for cooldown or check concurrent calls/tier limits in the Sarvam dashboard.",
      });
    }
  }

  // Cartesia
  if (!creds.cartesia_api_key) {
    items.push({
      severity: "info",
      provider: "Cartesia",
      issue: "CARTESIA_API_KEY is not configured (optional fallback TTS).",
      fix: "Only required if you want Cartesia as a secondary TTS fallback behind Sarvam.",
    });
  } else if (probes?.cartesia_voices?.http_status === 402 || circuits.cartesia_tts?.last_http_status === 402) {
    items.push({
      severity: "warning",
      provider: "Cartesia",
      issue: "Cartesia returned HTTP 402 — credits exhausted.",
      fix: "Check Cartesia billing credits or remove Cartesia from fallback routing if relying solely on Sarvam.",
    });
  } else if (probes?.cartesia_voices?.http_status === 401 || probes?.cartesia_voices?.http_status === 403) {
    items.push({
      severity: "warning",
      provider: "Cartesia",
      issue: `Cartesia returned HTTP ${probes.cartesia_voices.http_status} — authentication failed.`,
      fix: "Rotate or update CARTESIA_API_KEY in Render Environment Variables.",
    });
  }

  // Inworld
  if (creds.inworld_api_key === false) {
    items.push({
      severity: "info",
      provider: "Inworld",
      issue: "INWORLD_API_KEY is not configured (optional fallback STT/LLM/TTS).",
      fix: "Set INWORLD_API_KEY in Render Environment Variables if enabling Inworld in fallback routing.",
    });
  } else {
    for (const [probeLabel, probeRes] of [
      ["Inworld voices", probes?.inworld_voices],
      ["Inworld models", probes?.inworld_models],
    ] as const) {
      if (!probeRes || probeRes.ok) continue;
      if (probeRes.http_status === 401 || probeRes.http_status === 403) {
        items.push({
          severity: "warning",
          provider: "Inworld",
          issue: `${probeLabel} probe returned HTTP ${probeRes.http_status} — authentication or scope failed.`,
          fix: "Verify INWORLD_API_KEY and workspace permissions in the Inworld portal.",
        });
      } else if (probeRes.http_status === 402) {
        items.push({
          severity: "warning",
          provider: "Inworld",
          issue: `${probeLabel} probe returned HTTP 402 — credits exhausted.`,
          fix: "Check Inworld billing/credits or rely on Sarvam/Groq routing.",
        });
      } else if (probeRes.http_status === 429) {
        items.push({
          severity: "warning",
          provider: "Inworld",
          issue: `${probeLabel} probe returned HTTP 429 — rate limited.`,
          fix: "Retry after cooldown or check Inworld rate limits.",
        });
      } else {
        items.push({
          severity: "warning",
          provider: "Inworld",
          issue: `${probeLabel} probe failed (${probeRes.http_status ? `HTTP ${probeRes.http_status}` : probeRes.error_type ?? "error"}).`,
          fix: "Confirm Inworld API availability and key configuration.",
        });
      }
    }
  }

  // OpenAI (explicitly distinguish HTTP 403 restricted key/scope/org/region vs HTTP 401 invalid key)
  if (!creds.openai_api_key) {
    items.push({
      severity: "warning",
      provider: "OpenAI",
      issue: "OPENAI_API_KEY is not configured.",
      fix: "Set OPENAI_API_KEY in Render if using OpenAI for LLM generation or fallback TTS/STT.",
    });
  } else if (probes?.openai_models?.http_status === 429 || circuits.openai_tts?.last_http_status === 429) {
    items.push({
      severity: "warning",
      provider: "OpenAI",
      issue: `OpenAI returned HTTP 429 (quota or rate limit${probes?.openai_models?.retry_after ? `, retry-after ${probes.openai_models.retry_after}s` : ""}).`,
      fix: "Check OpenAI API billing/quota limits or ensure Groq is active for low-latency LLM turns.",
    });
  } else if (probes?.openai_models?.http_status === 403) {
    items.push({
      severity: "critical",
      provider: "OpenAI",
      issue: "OpenAI returned HTTP 403 — access forbidden (distinct from invalid key HTTP 401).",
      fix: "Check if OPENAI_API_KEY is a restricted project key missing the models.read scope, or if the organization, project, or region is blocked from calling /v1/models. Grant models.read scope or replace with an unrestricted project key.",
    });
  } else if (probes?.openai_models?.http_status === 401) {
    items.push({
      severity: "critical",
      provider: "OpenAI",
      issue: "OpenAI returned HTTP 401 — invalid or revoked API key.",
      fix: "Verify or rotate OPENAI_API_KEY in Render Environment Variables and redeploy.",
    });
  }

  // Groq
  if (!creds.groq_api_key) {
    items.push({
      severity: "info",
      provider: "Groq",
      issue: "GROQ_API_KEY is not configured.",
      fix: "Optional: configuring Groq gives lower-latency LLM/STT fallback when Sarvam or OpenAI is unavailable.",
    });
  } else if (probes?.groq_models && !probes.groq_models.ok) {
    items.push({
      severity: "warning",
      provider: "Groq",
      issue: `Groq models probe failed (${probes.groq_models.http_status ? `HTTP ${probes.groq_models.http_status}` : probes.groq_models.error_type ?? "error"}).`,
      fix: "Verify GROQ_API_KEY and quota status in Groq Console.",
    });
  } else if (
    probes?.groq_models?.ok &&
    Array.isArray(probes.groq_models.available_target_models) &&
    probes.groq_models.available_target_models.length === 0
  ) {
    items.push({
      severity: "warning",
      provider: "Groq",
      issue: "Groq responded OK, but none of the configured target models were returned in /models.",
      fix: "Update the configured Groq LLM/STT model names in Render to match an active model available to this Groq account.",
    });
  }

  // Twilio
  if (!creds.twilio_account_sid || !creds.twilio_auth_token || !creds.twilio_from_number) {
    items.push({
      severity: "critical",
      provider: "Twilio",
      issue: "One or more required Twilio credentials (SID, Auth Token, From Number) are missing.",
      fix: "Set TWILIO_ACCOUNT_SID, TWILIO_AUTH_TOKEN, and TWILIO_FROM_NUMBER in Render Environment Variables.",
    });
  } else if (probes?.twilio && !probes.twilio.ok) {
    items.push({
      severity: "critical",
      provider: "Twilio",
      issue: `Twilio API check failed (${probes.twilio.account?.http_status ? `HTTP ${probes.twilio.account.http_status}` : probes.twilio.error_type ?? "error"}).`,
      fix: "Confirm TWILIO_ACCOUNT_SID and TWILIO_AUTH_TOKEN are valid and account is active.",
    });
  } else if (probes?.twilio?.balance?.balance !== undefined) {
    const numericBalance = Number.parseFloat(probes.twilio.balance.balance);
    if (!Number.isNaN(numericBalance) && numericBalance <= 0) {
      items.push({
        severity: "critical",
        provider: "Twilio",
        issue: `Twilio balance is ${probes.twilio.balance.balance} ${probes.twilio.balance.currency ?? ""}.`,
        fix: "Top up Twilio balance before placing live outbound calls.",
      });
    }
  }

  // WhatsApp
  for (const blocker of report.whatsapp.blockers) {
    items.push({
      severity: "warning",
      provider: "WhatsApp",
      issue: blocker,
      fix: "Configure TWILIO_WHATSAPP_FROM, valid HX appointment Content SIDs, and HTTPS PUBLIC_WEBHOOK_BASE_URL in Render.",
    });
  }
  if (report.whatsapp.is_twilio_sandbox) {
    items.push({
      severity: "info",
      provider: "WhatsApp",
      issue: "Using Twilio WhatsApp Sandbox sender (+14155238886).",
      fix: "Recipients must join the sandbox from WhatsApp before test confirmations can be delivered (error 63015 otherwise).",
    });
  }
  const hasEmptyContentTemplates =
    Array.isArray(probes?.twilio?.content_templates) && probes.twilio.content_templates.length === 0;
  const waFailures = (probes?.twilio?.recent_messages ?? []).filter(
    (m) => m.channel === "whatsapp" && m.error_code
  );
  const wa63007Failures = waFailures.filter((m) => String(m.error_code) === "63007");
  if (wa63007Failures.length > 0) {
    items.push({
      severity: "critical",
      provider: "WhatsApp",
      issue: `${wa63007Failures.length} recent WhatsApp message(s) failed with Twilio error 63007 (sender channel not found)${
        hasEmptyContentTemplates ? " and content_templates is empty ([])" : ""
      }.`,
      fix:
        explainTwilioErrorCode("63007") +
        (hasEmptyContentTemplates
          ? " No approved Content Templates were returned for this account, so template sends cannot succeed until created and approved in Twilio Messaging -> Content Template Builder."
          : ""),
    });
  } else if (waFailures[0]) {
    const desc = explainTwilioErrorCode(waFailures[0].error_code) ?? "Check Twilio Messaging logs for details.";
    items.push({
      severity: "warning",
      provider: "WhatsApp",
      issue: `Recent WhatsApp message failed with Twilio error ${waFailures[0].error_code}.`,
      fix: desc,
    });
  }
  if (hasEmptyContentTemplates && wa63007Failures.length === 0) {
    items.push({
      severity: "warning",
      provider: "WhatsApp",
      issue: "Twilio returned zero approved Content Templates (content_templates: []).",
      fix: "Create and approve WhatsApp Content Templates (HX... SIDs) in Twilio Messaging -> Content Template Builder for appointment/location confirmations.",
    });
  }

  // Infra
  if (report.infra?.database && !report.infra.database.ok) {
    items.push({
      severity: "critical",
      provider: "PostgreSQL",
      issue: `Database health probe failed (${report.infra.database.error_type ?? "error"}).`,
      fix: "Check DATABASE_URL, SSL mode, and Neon/PostgreSQL availability.",
    });
  }
  if (report.infra?.redis && !report.infra.redis.ok) {
    items.push({
      severity: "critical",
      provider: "Redis",
      issue: `Redis PING failed (${report.infra.redis.error_type ?? "error"}).`,
      fix: "Check REDIS_URL and Upstash/Redis connectivity from Render.",
    });
  }

  // Surface remediation from structured provider health cards (avoid duplicates)
  if (report.providers) {
    const seen = new Set(items.map((i) => `${i.provider.toLowerCase()}:${i.issue.toLowerCase().slice(0, 32)}`));
    for (const entry of orderProviderCards(report.providers)) {
      if (!entry.reported) continue;
      const card = entry.card;
      if (
        card.status !== "auth_failed" &&
        card.status !== "quota_exhausted" &&
        card.status !== "rate_limited" &&
        card.status !== "unavailable" &&
        card.status !== "unsupported_language"
      ) {
        continue;
      }
      const firstWord = entry.displayName.toLowerCase().split(" ")[0] ?? "";
      const alreadyMentioned = items.some(
        (existing) =>
          Boolean(firstWord) &&
          existing.provider.toLowerCase().includes(firstWord) &&
          (card.last_http_status ? existing.issue.includes(String(card.last_http_status)) : false)
      );
      if (alreadyMentioned) continue;
      const issue = card.detail?.trim() || `${entry.displayName} status is ${providerStatusLabel(card.status)}.`;
      const dedupeKey = `${entry.displayName.toLowerCase()}:${issue.toLowerCase().slice(0, 32)}`;
      if (seen.has(dedupeKey)) continue;
      seen.add(dedupeKey);
      items.push({
        severity:
          card.status === "auth_failed" || card.status === "quota_exhausted" ? "critical" : "warning",
        provider: entry.displayName,
        issue,
        fix: card.remediation?.trim() || `Review ${entry.displayName} credentials, quota, and routing configuration.`,
      });
    }
  }

  // Voice readiness blockers
  for (const [lang, status] of Object.entries(report.voice_readiness)) {
    for (const blocker of [...status.speech_blockers, ...status.call_blockers]) {
      items.push({
        severity: "critical",
        provider: `Voice (${lang})`,
        issue: blocker,
        fix: "Resolve the listed blocker before starting live calls in Test Lab.",
      });
    }
  }

  // Event loop lag warning
  if (report.runtime.event_loop_max_lag_ms > 1000) {
    items.push({
      severity: "warning",
      provider: "Render Runtime",
      issue: `Peak event-loop lag reached ${report.runtime.event_loop_max_lag_ms.toFixed(0)} ms (current: ${report.runtime.event_loop_lag_ms.toFixed(1)} ms).`,
      fix: "Often caused by Render free-tier startup/CPU throttling. Monitor current lag during real calls; keep AUTO_START_VOICE_WORKER=false.",
    });
  }

  // Webhook HTTPS check
  if (report.runtime.webhook_base.scheme !== "https") {
    items.push({
      severity: "critical",
      provider: "Webhooks",
      issue: "PUBLIC_WEBHOOK_BASE_URL is not configured with HTTPS.",
      fix: "Set PUBLIC_WEBHOOK_BASE_URL=https://jkr-api.onrender.com in Render Environment Variables.",
    });
  }

  return items;
}
