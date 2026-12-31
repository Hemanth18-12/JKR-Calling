import type { CallDetail } from "@jkr/contracts";

const INPUT_STATUS: Record<string, string> = {
  recognized: "Customer speech recognized",
  silence: "No speech detected in captured audio",
  unrecognized: "Audio captured but no usable transcript returned",
  recording_missing: "No recording URL received from telephony",
  recording_fetch_failed: "Could not retrieve customer audio",
  audio_invalid: "Audio could not be decoded",
  stt_failed: "Speech recognition failed",
  turn_processing_failed: "Turn processing exceeded its deadline or failed",
};

export function inputStatusLabel(status: string): string {
  return INPUT_STATUS[status] ?? "Unclassified input event";
}

export function languageLabel(language: string | null | undefined): string {
  const labels: Record<string, string> = {
    "te-IN": "Telugu", te: "Telugu", "te-en-IN": "Telugu + English",
    "hi-IN": "Hindi", hi: "Hindi", "hi-en-IN": "Hindi + English",
    "en-IN": "English", "en-US": "English", en: "English",
  };
  return language ? labels[language] ?? language : "Not recorded";
}

export function formatDuration(seconds: number | null | undefined): string {
  if (seconds == null || !Number.isFinite(seconds) || seconds < 0) return "Not recorded";
  const total = Math.floor(seconds);
  const minutes = Math.floor(total / 60);
  return `${minutes}:${String(total % 60).padStart(2, "0")}`;
}

export function summarizeCall(call: Pick<CallDetail, "turns" | "audio_input_diagnostics" | "outcome" | "end_reason">) {
  const customer = call.turns.filter(t => t.speaker === "customer" && t.text.trim());
  const assistant = call.turns.filter(t => t.speaker === "agent" && t.text.trim());
  const input = call.audio_input_diagnostics ?? [];
  const latestInput = input[input.length - 1];
  const lastCustomer = customer[customer.length - 1];
  const lastReply = lastCustomer
    ? call.turns.find(t => t.speaker === "agent" && t.sequence_index > lastCustomer.sequence_index)
    : undefined;
  return {
    customerCount: customer.length,
    assistantCount: assistant.length,
    lastCustomer,
    lastReply,
    latestInput,
    status: customer.length ? "Customer transcript recorded" : input.length
      ? "No customer transcript" : "No customer transcript or input diagnostic recorded",
    summary: customer.length
      ? `${customer.length} customer and ${assistant.length} assistant turns recorded.`
      : assistant.length ? "An assistant turn was saved, but no customer turn was transcribed. This does not establish whether the customer spoke or the audio path failed."
      : "No conversation was transcribed.",
  };
}

export function summarizeLatency(metrics: CallDetail["latency_metrics"] = []) {
  // Never combine simulated timing with observed provider timing.
  const live = metrics.filter(m => !m.is_simulated && Number.isFinite(m.duration_ms) && m.duration_ms >= 0);
  const simulated = metrics.filter(m => m.is_simulated && Number.isFinite(m.duration_ms) && m.duration_ms >= 0);
  const source = live.length ? live : simulated;
  const mean = (predicate: (stage: string) => boolean) => {
    const selected = source.filter(m => predicate(m.stage));
    return selected.length ? Math.round(selected.reduce((sum, m) => sum + m.duration_ms, 0) / selected.length) : null;
  };
  const onsetSamples = source.filter(m => m.stage === "speech_end_to_media")
    .map(m => m.duration_ms).sort((a, b) => a - b);
  const percentile = (fraction: number) => onsetSamples.length
    ? onsetSamples[Math.ceil(fraction * onsetSamples.length) - 1] ?? null
    : null;
  return {
    onsetSamples: onsetSamples.length,
    onsetP50: percentile(0.5),
    onsetP95: percentile(0.95),
    handset: live.length ? mean(s => s === "handset_response_onset") : null,
    kind: live.length ? "Measured backend" : simulated.length ? "Simulated" : "Not measured",
    stt: mean(s => s === "stt_transcribe"),
    endpoint: mean(s => s === "speech_end_to_commit"),
    firstToken: mean(s => s === "llm_ttft" || s === "engine_llm_ttft"),
    greeting: mean(s => s === "answer_to_first_media"),
    onset: mean(s => s === "speech_end_to_media"),
    media: mean(s => s === "turn_to_first_media"),
    streamFinalize: mean(s => s === "stt_stream_finalize"),
    llm: mean(s => s === "engine_generation"),
    tts: mean(s => s === "tts_synthesize"),
    firstAudio: mean(s => s === "tts_stream_first_audio"),
    fetch: mean(s => s === "twilio_recording_fetch"),
    total: mean(s => s === "turn_total_backend"),
  };
}
