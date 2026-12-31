import { test } from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

import {
  ALL_PROVIDER_STATUSES,
  REQUIRED_PROVIDER_SLOTS,
  buildRecommendations,
  circuitBadgeVariant,
  circuitStatusLabel,
  explainTwilioErrorCode,
  orderProviderCards,
  providerStatusBadge,
  providerStatusLabel,
} from "../lib/provider-diagnostics-helpers.ts";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const webRoot = path.resolve(__dirname, "..");

function baseReport(overrides = {}) {
  return {
    env: "production",
    git_commit: "43c2c6b8",
    probe_executed: true,
    probe_sarvam_tts_executed: false,
    runtime: {
      enable_live_calls: true,
      testlab_verified_numbers_enabled: true,
      authorized_test_numbers_count: 1,
      authorized_test_numbers_valid: true,
      voice_transport: "media_stream",
      configured_tts_provider: "sarvam",
      effective_stt_mode: "streaming",
      effective_tts_mode: "streaming",
      effective_turn_detection_mode: "hybrid",
      effective_barge_in_enabled: true,
      conversation_engine_mode: "v2",
      llm_response_mode: "streaming",
      stt_stream_failure_policy: "fallback",
      tts_stream_failure_policy: "fallback",
      greeting_cache_enabled: true,
      short_turns_enabled: false,
      sarvam_realtime_v4_enabled: true,
      twilio_say_fallback_enabled: false,
      auto_start_voice_worker: false,
      webhook_base: { configured: true, scheme: "https", host: "jkr-api.onrender.com" },
      event_loop_lag_ms: 0.2,
      event_loop_max_lag_ms: 450,
    },
    credentials_present: {
      sarvam_api_key: true,
      sarvam_tts_api_key: false,
      cartesia_api_key: true,
      inworld_api_key: true,
      openai_api_key: true,
      groq_api_key: true,
      twilio_account_sid: true,
      twilio_auth_token: true,
      twilio_from_number: true,
      twilio_from_number_masked: "****0006",
      s3_endpoint_configured: false,
      firebase_project_id: "jkr-calling-d62f9",
    },
    tts_circuits: {
      sarvam_tts: { available: true, cooldown_seconds: 0, last_http_status: null, last_category: null },
      cartesia_tts: { available: true, cooldown_seconds: 0, last_http_status: null, last_category: null },
      openai_tts: { available: true, cooldown_seconds: 0, last_http_status: null, last_category: null },
    },
    voice_readiness: {
      "te-IN": { ready: true, stt_routes: ["sarvam"], tts_routes: ["sarvam"], speech_blockers: [], call_blockers: [], warnings: [] },
    },
    whatsapp: {
      enabled: true,
      provider: "twilio",
      sender_configured: true,
      sender_masked: "****8886",
      is_twilio_sandbox: true,
      webhook_secret_set: true,
      callback_url: { configured: true, scheme: "https", host: "jkr-api.onrender.com" },
      appointment_templates: { en: { configured: true, valid_hx_format: true, masked_sid: "HX****f9" } },
      location_templates: {},
      ready: true,
      blockers: [],
    },
    free_tier_tts_alternatives: [],
    infra: {
      database: { ok: true, latency_ms: 12 },
      redis: { ok: true, latency_ms: 4 },
    },
    probes: {
      twilio: {
        ok: true,
        account: { status: "active", type: "Full", sid_masked: "AC****1234" },
        balance: { balance: "12.50", currency: "USD" },
        recent_messages: [],
      },
      cartesia_voices: { ok: true, http_status: 200, voice_count: 10 },
      openai_models: { ok: true, http_status: 200, model_count: 50 },
      groq_models: { ok: true, http_status: 200, model_count: 15, available_target_models: ["llama-3.3-70b-versatile"] },
    },
    ...overrides,
  };
}

test("admin diagnostics page enforces super-admin redirect gating and non-billable default", () => {
  const pageSrc = fs.readFileSync(path.join(webRoot, "app/admin/diagnostics/page.tsx"), "utf8");
  assert.match(pageSrc, /if\s*\(!me\)\s*\{\s*redirect\("\/admin\/login"\)/);
  assert.match(pageSrc, /!me\.user\.is_platform_super_admin/);
  assert.match(pageSrc, /redirect\("\/admin\/login\?error=forbidden"\)/);
  assert.match(pageSrc, /probe:\s*false/);
  assert.doesNotMatch(pageSrc, /probeSarvamTts:\s*true/);
  assert.doesNotMatch(pageSrc, /jkr-api\.onrender\.com\/api\/v1/);
});

test("diagnostics client defaults Sarvam 2-char probe OFF, supports structured providers and legacy fallback", () => {
  const clientSrc = fs.readFileSync(path.join(webRoot, "components/admin-provider-diagnostics.tsx"), "utf8");
  assert.match(clientSrc, /useState\(false\)/);
  assert.match(clientSrc, /href="\/admin"/);
  assert.match(clientSrc, /Copy Redacted Report/);
  assert.match(clientSrc, /Run Diagnostics/);
  assert.match(clientSrc, /orderProviderCards\(report\.providers\)/);
  assert.match(clientSrc, /!hasStructuredProviders/);
  assert.match(clientSrc, /report\?\.routing/);
  assert.match(clientSrc, /available_target_models/);
  assert.match(clientSrc, /inworld_voices/);
  assert.match(clientSrc, /inworld_models/);
  for (const label of ["Sarvam AI", "Cartesia", "OpenAI", "Groq", "Twilio Voice", "WhatsApp", "PostgreSQL", "Redis"]) {
    assert.ok(clientSrc.includes(label), `Missing legacy fallback provider card: ${label}`);
  }
  const requiredNames = REQUIRED_PROVIDER_SLOTS.map((s) => s.label);
  for (const name of [
    "Sarvam STT",
    "Sarvam TTS (Primary)",
    "Groq STT",
    "Groq LLM",
    "Cartesia TTS",
    "Inworld STT",
    "Inworld LLM",
    "Inworld TTS",
    "OpenAI",
    "Twilio Voice",
    "WhatsApp",
    "PostgreSQL",
    "Redis",
    "Render Runtime",
  ]) {
    assert.ok(requiredNames.includes(name), `Missing required provider slot: ${name}`);
  }
});

test("all 8 provider health statuses have distinct labels and styling", () => {
  const expectedLabels = new Map([
    ["configured", "Configured"],
    ["not_tested", "Not tested"],
    ["healthy", "Healthy"],
    ["auth_failed", "Authentication failed"],
    ["quota_exhausted", "Quota exhausted"],
    ["rate_limited", "Rate limited"],
    ["unavailable", "Temporarily unavailable"],
    ["unsupported_language", "Unsupported language"],
  ]);
  const seenLabels = new Set();
  const seenClasses = new Set();
  for (const status of ALL_PROVIDER_STATUSES) {
    assert.equal(providerStatusLabel(status), expectedLabels.get(status));
    const style = providerStatusBadge(status);
    seenLabels.add(style.label);
    seenClasses.add(style.className);
  }
  assert.equal(seenLabels.size, 8);
  assert.equal(seenClasses.size, 8);
});

test("orderProviderCards returns all 14 required entries in order, matches aliases, and preserves extras", () => {
  const ordered = orderProviderCards({
    postgres: {
      name: "PostgreSQL",
      category: "Infrastructure",
      status: "healthy",
      configured: true,
      verified: true,
    },
    sarvam_tts: {
      name: "Sarvam TTS",
      category: "TTS",
      status: "quota_exhausted",
      configured: true,
      verified: true,
      active_model: "bulbul:v3",
      supported_languages: ["te-IN", "hi-IN", "en-IN"],
    },
    custom_vendor: {
      name: "Custom Vendor",
      category: "TTS",
      status: "configured",
      configured: true,
      verified: false,
    },
  });
  assert.equal(ordered.length, 15);
  assert.equal(ordered[0].displayName, "Sarvam STT");
  assert.equal(ordered[0].reported, false);
  assert.equal(ordered[1].displayName, "Sarvam TTS (Primary)");
  assert.equal(ordered[1].primary, true);
  assert.equal(ordered[1].card.status, "quota_exhausted");
  const pg = ordered.find((e) => e.displayName === "PostgreSQL");
  assert.equal(pg?.reported, true);
  assert.equal(pg?.card.status, "healthy");
  assert.equal(ordered[14].displayName, "Custom Vendor");
});

test("circuit status helpers classify 401, 402, 403, 429, missing keys, and healthy probes accurately", () => {
  assert.equal(circuitBadgeVariant(false), "danger");
  assert.equal(circuitStatusLabel(false), "Missing Key");
  assert.equal(circuitBadgeVariant(true, undefined, { ok: false, http_status: 402 }), "danger");
  assert.match(circuitStatusLabel(true, undefined, { ok: false, http_status: 402 }), /402/);
  assert.match(circuitStatusLabel(true, undefined, { ok: false, http_status: 401 }), /Invalid Key/);
  assert.match(circuitStatusLabel(true, undefined, { ok: false, http_status: 403 }), /Restricted \/ Forbidden/);
  assert.equal(
    circuitBadgeVariant(true, { available: false, cooldown_seconds: 25, last_http_status: 429, last_category: "rate_limited" }),
    "warning"
  );
  assert.equal(
    circuitBadgeVariant(true, { available: true, cooldown_seconds: 0, last_http_status: null, last_category: null }, { ok: true, http_status: 200 }),
    "success"
  );
});

test("recommendations flag Sarvam 402, Cartesia 402, OpenAI 403 vs 401, Groq missing target models, Inworld probe error, and Twilio 63007 with empty content templates", () => {
  const report403 = baseReport({
    runtime: { ...baseReport().runtime, event_loop_max_lag_ms: 2968 },
    tts_circuits: {
      sarvam_tts: { available: false, cooldown_seconds: 200, last_http_status: 402, last_category: "payment_required" },
      cartesia_tts: { available: false, cooldown_seconds: 200, last_http_status: 402, last_category: "payment_required" },
      openai_tts: { available: true, cooldown_seconds: 0, last_http_status: null, last_category: null },
    },
    probes: {
      twilio: {
        ok: true,
        account: { status: "active", type: "Full" },
        balance: { balance: "10.00", currency: "USD" },
        content_templates: [],
        recent_messages: Array.from({ length: 6 }, (_, i) => ({
          sid_masked: `SM****000${i}`,
          channel: "whatsapp",
          direction: "outbound-api",
          status: "failed",
          error_code: 63007,
          to_masked: "****1606",
          date_sent: "2026-12-31",
        })),
      },
      openai_models: { ok: false, http_status: 403, category: "auth_failed" },
      groq_models: { ok: true, http_status: 200, model_count: 8, available_target_models: [] },
      inworld_voices: { ok: false, http_status: 401, category: "auth_failed" },
    },
  });

  const recs403 = buildRecommendations(report403);
  assert.ok(recs403.some((r) => r.provider.includes("Sarvam") && r.severity === "critical" && /402/.test(r.issue)));
  assert.ok(recs403.some((r) => r.provider === "Cartesia" && /402/.test(r.issue)));
  const openai403 = recs403.find((r) => r.provider === "OpenAI");
  assert.ok(openai403 && openai403.severity === "critical");
  assert.match(openai403.fix, /models\.read/);
  assert.match(openai403.issue, /403/);
  assert.ok(recs403.some((r) => r.provider === "Groq" && /target models/i.test(r.issue)));
  assert.ok(recs403.some((r) => r.provider === "Inworld" && /401/.test(r.issue)));
  const waRec = recs403.find((r) => r.provider === "WhatsApp" && /63007/.test(r.issue));
  assert.ok(waRec && waRec.severity === "critical");
  assert.match(waRec.issue, /6 recent WhatsApp message/);
  assert.match(waRec.issue, /content_templates/);
  assert.match(explainTwilioErrorCode(63007) ?? "", /Content Template/);
  assert.match(explainTwilioErrorCode(63015) ?? "", /Sandbox/);
  assert.ok(recs403.some((r) => r.provider === "Render Runtime" && /2968/.test(r.issue)));

  const report401 = baseReport({
    probes: {
      ...baseReport().probes,
      openai_models: { ok: false, http_status: 401, category: "auth_failed" },
    },
  });
  const openai401 = buildRecommendations(report401).find((r) => r.provider === "OpenAI");
  assert.ok(openai401 && /401/.test(openai401.issue));
  assert.doesNotMatch(openai401.fix, /models\.read/);
});
