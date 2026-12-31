import type {
  CircuitStatus,
  HttpProbeResult,
  ProviderDiagnosticsReport,
} from "@jkr/sdk";

export type DiagnosticRecommendation = {
  severity: "critical" | "warning" | "info";
  provider: string;
  issue: string;
  fix: string;
};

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
    "63007": "Twilio WhatsApp sender channel not found for this account.",
    "63015": "Recipient has not joined the Twilio WhatsApp Sandbox yet.",
    "63016": "Outside 24-hour customer care window; an approved WhatsApp Content Template SID is required.",
    "63018": "WhatsApp rate limit exceeded.",
    "63024": "Invalid WhatsApp recipient phone number.",
    "63032": "WhatsApp message cannot be delivered to this number.",
  };
  return map[key] ?? null;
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
    if (probe.http_status === 401 || probe.http_status === 403) return `HTTP ${probe.http_status} (Auth Failed)`;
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

  // OpenAI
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
  } else if (probes?.openai_models?.http_status === 401 || probes?.openai_models?.http_status === 403) {
    items.push({
      severity: "critical",
      provider: "OpenAI",
      issue: `OpenAI returned HTTP ${probes.openai_models.http_status} — authentication failed.`,
      fix: "Update OPENAI_API_KEY in Render Environment Variables.",
    });
  }

  // Groq
  if (!creds.groq_api_key) {
    items.push({
      severity: "info",
      provider: "Groq",
      issue: "GROQ_API_KEY is not configured.",
      fix: "Optional: configuring Groq gives lower-latency LLM fallback when OpenAI is rate-limited.",
    });
  } else if (probes?.groq_models && !probes.groq_models.ok) {
    items.push({
      severity: "warning",
      provider: "Groq",
      issue: `Groq models probe failed (${probes.groq_models.http_status ? `HTTP ${probes.groq_models.http_status}` : probes.groq_models.error_type ?? "error"}).`,
      fix: "Verify GROQ_API_KEY and quota status in Groq Console.",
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
  const waFailures = (probes?.twilio?.recent_messages ?? []).filter(
    (m) => m.channel === "whatsapp" && m.error_code
  );
  const latestWaFailure = waFailures[0];
  if (latestWaFailure) {
    const desc = explainTwilioErrorCode(latestWaFailure.error_code) ?? "Check Twilio Messaging logs for details.";
    items.push({
      severity: "warning",
      provider: "WhatsApp",
      issue: `Recent WhatsApp message failed with Twilio error ${latestWaFailure.error_code}.`,
      fix: desc,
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
