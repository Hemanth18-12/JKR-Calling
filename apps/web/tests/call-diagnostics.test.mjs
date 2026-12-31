import { test } from "node:test";
import { mayStopCall, isTerminalCall } from "../lib/call-test-state.ts";
import assert from "node:assert/strict";
import { summarizeCall, summarizeLatency, formatDuration, inputStatusLabel, languageLabel } from "../lib/call-diagnostics.ts";
const turn = (speaker, text, sequence_index) => ({speaker, text, sequence_index});
const metric = (stage, duration_ms, is_simulated = false) => ({stage,duration_ms,is_simulated});

test("a greeting alone cannot produce a customer transcript or intent", () => {
  const result = summarizeCall({
    turns: [turn("agent", "Hello", 0)],
    audio_input_diagnostics:[{status:"stt_failed",recorded_at:"2026-12-29T00:00:00Z"}],
  });
  assert.equal(result.customerCount, 0);
  assert.equal(result.assistantCount, 1);
  assert.equal(result.lastCustomer, undefined);
  assert.equal(result.lastReply, undefined);
  assert.match(result.summary, /no customer turn was transcribed/);
  assert.equal(inputStatusLabel(result.latestInput.status), "Speech recognition failed");
  assert.match(inputStatusLabel("turn_processing_failed"), /deadline/);
});
test("actual customer and response are retained without guessing their language or intent", () => {
  const result = summarizeCall({ turns: [
    turn("agent","Hi",0),turn("customer","మీ దగ్గర shirts ఉంటాయా?",1),turn("agent","Yes, అండి.",2)
  ]});
  assert.equal(result.customerCount,1);
  assert.equal(result.lastCustomer.text,"మీ దగ్గర shirts ఉంటాయా?");
  assert.equal(result.lastReply.text,"Yes, అండి.");
  assert.equal(languageLabel("te-en-IN"),"Telugu + English");
  assert.equal(languageLabel(null),"Not recorded");
});
test("no metrics remains no metrics, never invented latency", () => {
  const result = summarizeLatency([]);
  assert.equal(result.kind,"Not measured");
  for (const value of [result.stt,result.llm,result.tts,result.total]) assert.equal(value,null);
});
test("real latency excludes simulated and unrelated stages, total not inferred", () => {
  const result = summarizeLatency([
    metric("stt_transcribe",200),metric("stt_transcribe",400),
    metric("stt_transcribe",90,true),metric("engine_generation",250),
    metric("engine_planning",10),metric("tts_synthesize",300),
    metric("tts_stream_first_audio",90),metric("turn_total_backend",515,true)
  ]);
  assert.equal(result.kind,"Measured backend");
  assert.equal(result.stt,300);assert.equal(result.llm,250);assert.equal(result.tts,300);
  assert.equal(result.firstAudio,90);assert.equal(result.total,null);
});
test("duration uses recorded time only and formats minutes correctly", () => {
  assert.equal(formatDuration(null),"Not recorded");
  assert.equal(formatDuration(65),"1:05");
  assert.equal(formatDuration(0),"0:00");
});

test("streaming timings distinguish answer, endpoint and reply", () => {
  const result = summarizeLatency([
    metric("engine_llm_ttft", 340), metric("answer_to_first_media", 550),
    metric("turn_to_first_media", 690), metric("speech_end_to_media", 1350)
  ]);
  assert.equal(result.firstToken, 340);
  assert.equal(result.greeting, 550);
  assert.equal(result.media, 690);
  assert.equal(result.onset, 1350);
  assert.equal(result.total, null);
});

test("server percentiles exclude simulated media, marks and invalid timings", () => {
  const timings = Array.from({ length: 20 }, (_, i) => metric("speech_end_to_media", 20 - i));
  const result = summarizeLatency([...timings, metric("speech_end_to_media", 999, true),
    metric("speech_end_to_media", -1), metric("playback_ack", 15)]);
  assert.equal(result.onsetSamples, 20);
  assert.equal(result.onsetP50, 10);
  assert.equal(result.onsetP95, 19);
  assert.equal(result.handset, null);
  assert.equal(summarizeLatency([metric("handset_response_onset", 9, true)]).handset, null);
});

test("call control follows supervisor roles and terminal status", () => {
  assert.equal(mayStopCall("agent_operator"), false);
  assert.equal(mayStopCall("workspace_owner"), true);
  assert.equal(mayStopCall("sales_manager"), true);
  assert.equal(mayStopCall("viewer", true), true);
  assert.equal(isTerminalCall("terminated"), true);
  assert.equal(isTerminalCall("in_progress"), false);
});
