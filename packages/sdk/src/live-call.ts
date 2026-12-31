import type { LiveTestCallCreate, LiveTestCallStarted } from "@jkr/contracts";

import { type ApiFetchOptions, apiFetch } from "./client";

function qs(workspaceId: string) {
  return `?${new URLSearchParams({ workspace_id: workspaceId }).toString()}`;
}

export type TestDestination = {
  id: string;
  masked: string;
  state: "pending" | "verified" | "failed";
  expires_at: string | null;
};
type DestinationList = {
  items: TestDestination[];
  enabled: boolean;
  can_send: boolean;
  admin_list_invalid: boolean;
};
const destinations = "/live-call/destinations";

export type SafeUrlSummary = {
  configured: boolean;
  scheme?: string | null;
  host?: string | null;
  has_trailing_slash?: boolean;
};

export type CircuitStatus = {
  available: boolean;
  cooldown_seconds: number;
  last_http_status: number | null;
  last_category: string | null;
};

export type HttpProbeResult = {
  ok: boolean;
  http_status?: number;
  elapsed_ms?: number;
  category?: string;
  retry_after?: string | null;
  model_count?: number;
  available_target_models?: string[];
  voice_count?: number;
  error_type?: string;
  note?: string;
  reason?: string;
};

export type ProviderHealthStatus =
  | "configured"
  | "not_tested"
  | "healthy"
  | "auth_failed"
  | "quota_exhausted"
  | "rate_limited"
  | "unavailable"
  | "unsupported_language";

export type ProviderHealthCard = {
  name: string;
  category: string;
  status: ProviderHealthStatus;
  configured: boolean;
  verified: boolean;
  active_model?: string | null;
  supported_languages?: string[];
  auth_status?: string | null;
  quota_status?: string | null;
  circuit_state?: string | null;
  cooldown_seconds?: number | null;
  last_success_at?: string | null;
  last_failure_at?: string | null;
  last_http_status?: number | null;
  detail?: string | null;
  remediation?: string | null;
};

export type ProviderRoutingOrder = {
  stt_order: string[];
  tts_order: string[];
  llm_order: string[];
};

export type TwilioProbeResult = {
  ok: boolean;
  reason?: string;
  error_type?: string;
  account?: {
    status?: string;
    type?: string;
    sid_masked?: string | null;
    ok?: boolean;
    http_status?: number | null;
  };
  balance?: {
    balance?: string;
    currency?: string;
    ok?: boolean;
    http_status?: number | null;
  };
  recent_calls?: Array<{
    sid_masked: string | null;
    direction: string | null;
    status: string | null;
    duration_s: string | null;
    to_masked: string | null;
    start_time: string | null;
  }>;
  recent_error_notifications?: Array<{
    error_code: string | number | null;
    log_level: string | null;
    call_sid_masked: string | null;
    date_created: string | null;
  }>;
  recent_messages?: Array<{
    sid_masked: string | null;
    channel: "whatsapp" | "sms";
    direction: string | null;
    status: string | null;
    error_code: number | string | null;
    to_masked: string | null;
    date_sent: string | null;
  }>;
  content_templates?:
    | Array<{
        sid_masked: string | null;
        friendly_name: string | null;
        language: string | null;
        types: string[];
      }>
    | { ok: boolean; http_status: number | null };
};

export type TemplateStatus = {
  configured: boolean;
  valid_hx_format: boolean;
  masked_sid: string | null;
};

export type LanguageVoiceReadiness = {
  ready: boolean;
  stt_routes: string[];
  tts_routes: string[];
  speech_blockers: string[];
  call_blockers: string[];
  warnings: string[];
};

export type ProviderDiagnosticsReport = {
  env: string;
  git_commit: string | null;
  probe_executed: boolean;
  probe_sarvam_tts_executed: boolean;
  runtime: {
    enable_live_calls: boolean;
    testlab_verified_numbers_enabled: boolean;
    authorized_test_numbers_count: number;
    authorized_test_numbers_valid: boolean;
    voice_transport: string;
    configured_tts_provider: string;
    effective_stt_mode: string;
    effective_tts_mode: string;
    effective_turn_detection_mode: string;
    effective_barge_in_enabled: boolean;
    conversation_engine_mode: string;
    llm_response_mode: string;
    stt_stream_failure_policy: string;
    tts_stream_failure_policy: string;
    greeting_cache_enabled: boolean;
    short_turns_enabled: boolean;
    sarvam_realtime_v4_enabled: boolean;
    twilio_say_fallback_enabled: boolean;
    auto_start_voice_worker: boolean;
    webhook_base: SafeUrlSummary;
    event_loop_lag_ms: number;
    event_loop_max_lag_ms: number;
  };
  credentials_present: {
    sarvam_api_key: boolean;
    sarvam_tts_api_key: boolean;
    cartesia_api_key: boolean;
    inworld_api_key?: boolean;
    openai_api_key: boolean;
    groq_api_key: boolean;
    twilio_account_sid: boolean;
    twilio_auth_token: boolean;
    twilio_from_number: boolean;
    twilio_from_number_masked: string | null;
    s3_endpoint_configured: boolean;
    firebase_project_id: string | null;
  };
  routing?: ProviderRoutingOrder;
  providers?: Record<string, ProviderHealthCard>;
  tts_circuits: Record<string, CircuitStatus>;
  voice_readiness: Record<string, LanguageVoiceReadiness>;
  whatsapp: {
    enabled: boolean;
    provider: string;
    sender_configured: boolean;
    sender_masked: string | null;
    is_twilio_sandbox: boolean;
    webhook_secret_set: boolean;
    callback_url: SafeUrlSummary;
    appointment_templates: Record<string, TemplateStatus>;
    location_templates: Record<string, TemplateStatus>;
    ready: boolean;
    blockers: string[];
  };
  free_tier_tts_alternatives: Array<{
    provider: string;
    free_monthly?: string;
    cost?: string;
    languages?: string[];
    voices?: Record<string, string>;
  }>;
  infra?: {
    database: {
      ok: boolean;
      latency_ms?: number;
      pool?: Record<string, unknown>;
      error_type?: string;
    };
    redis: {
      ok: boolean;
      latency_ms?: number;
      error_type?: string;
    };
  };
  probes?: {
    twilio?: TwilioProbeResult;
    cartesia_voices?: HttpProbeResult;
    inworld_voices?: HttpProbeResult;
    inworld_models?: HttpProbeResult;
    openai_models?: HttpProbeResult;
    groq_models?: HttpProbeResult;
    sarvam_balance_api?: { available: boolean; note: string };
    sarvam_tts_minimal?: HttpProbeResult;
  };
};

export const liveCallApi = {
  destinations: (workspaceId: string, opts?: ApiFetchOptions) =>
    apiFetch<DestinationList>(destinations + qs(workspaceId), opts),
  requestCode: (workspaceId: string, data: { phone: string } | { destination_id: string }) =>
    apiFetch<TestDestination>(destinations + qs(workspaceId), { method: "POST", body: { ...data, consent: true } }),
  verify: (workspaceId: string, id: string, code: string) =>
    apiFetch<TestDestination>(`${destinations}/${id}/verify${qs(workspaceId)}`, { method: "POST", body: { code } }),
  remove: (workspaceId: string, id: string) =>
    apiFetch<{removed: boolean}>(`${destinations}/${id}${qs(workspaceId)}`, { method: "DELETE" }),
  start: (workspaceId: string, data: LiveTestCallCreate, opts?: ApiFetchOptions) =>
    apiFetch<LiveTestCallStarted>(`/live-call${qs(workspaceId)}`, { ...opts, method: "POST", body: data }),
  adminProviderDiagnostics: (opts?: { probe?: boolean; probeSarvamTts?: boolean; cookieHeader?: string }) => {
    const params = new URLSearchParams();
    params.set("probe", opts?.probe ? "true" : "false");
    params.set("probe_sarvam_tts", opts?.probeSarvamTts ? "true" : "false");
    return apiFetch<ProviderDiagnosticsReport>(`/live-call/admin/provider-diagnostics?${params.toString()}`, {
      method: "GET",
      cookieHeader: opts?.cookieHeader,
    });
  },
};
