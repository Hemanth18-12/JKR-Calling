import { NextResponse } from "next/server";
import { getServerSession } from "@/lib/session";
import { TOUR_SCRIPTS } from "@/lib/guided-tour-scripts";
import {
  approvedTourNarration,
  paidTourNarrationEnabled,
} from "@/lib/tour-tts-policy";

// Browser narration is the no-cost default. Paid narration is isolated from
// calling credentials and restricted to authenticated, predefined tour steps.
const fallback = () =>
  NextResponse.json(
    { fallback: "browser" },
    { headers: { "Cache-Control": "no-store" } },
  );
const cache = new Map<string, string>();
const pending = new Map<string, Promise<string | null>>();
let budgetWindow = Date.now();
let providerRequests = 0;

function takeProcessBudget() {
  const now = Date.now();
  if (now - budgetWindow >= 60_000) {
    budgetWindow = now;
    providerRequests = 0;
  }
  if (providerRequests >= 6) return false;
  providerRequests += 1;
  return true;
}

async function synthesize(text: string, language: string) {
  const apiKey = process.env.SARVAM_TOUR_TTS_API_KEY;
  if (!apiKey) return null;
  try {
    const response = await fetch("https://api.sarvam.ai/text-to-speech", {
      method: "POST",
      headers: {
        "api-subscription-key": apiKey,
        "Content-Type": "application/json",
      },
      body: JSON.stringify({
        text,
        language_code: language,
        speaker: "kavitha",
        model: "bulbul:v3",
        pace: 1.0,
      }),
      signal: AbortSignal.timeout(6000),
      cache: "no-store",
    });
    if (!response.ok) {
      console.warn("Guided tour TTS unavailable", response.status);
      return null;
    }
    const data = await response.json();
    const audio = data?.audios?.[0];
    // WAV base64 starts with UklGR; do not forward provider error payloads.
    return typeof audio === "string" &&
      audio.startsWith("UklGR") &&
      audio.length <= 1_500_000
      ? audio
      : null;
  } catch {
    console.warn("Guided tour narration unavailable; using browser voice");
    return null;
  }
}

export async function POST(req: Request) {
  if (!paidTourNarrationEnabled(process.env)) return fallback();
  try {
    // Require the actual application session, not merely a cookie's presence.
    if (!(await getServerSession())) return fallback();
    const size = Number(req.headers.get("content-length") || 0);
    if (!Number.isFinite(size) || size > 12_000) return fallback();
    const rawBody = await req.text();
    if (Buffer.byteLength(rawBody, "utf8") > 12_000) return fallback();
    const approved = approvedTourNarration(JSON.parse(rawBody), TOUR_SCRIPTS);
    if (!approved) return fallback();
    const key = `${approved.language}:${approved.text}`;
    let audio = cache.get(key);
    if (!audio) {
      let request = pending.get(key);
      if (!request) {
        if (!takeProcessBudget()) return fallback();
        request = synthesize(approved.text, approved.language);
        pending.set(key, request);
      }
      try {
        const result = await request;
        if (!result) return fallback();
        audio = result;
        if (cache.size >= 8) cache.delete(cache.keys().next().value!);
        cache.set(key, audio);
      } finally {
        pending.delete(key);
      }
    }
    return NextResponse.json(
      {
        audioBase64: audio,
        provider: "sarvam",
        language_code: approved.language,
      },
      { headers: { "Cache-Control": "private, no-store" } },
    );
  } catch {
    return fallback();
  }
}
