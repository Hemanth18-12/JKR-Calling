"use client";

import * as React from "react";
import { AudioLines, Play, Square } from "lucide-react";
import { pickLocalVoice, PREVIEW_SAMPLES, type PreviewLanguage } from "@/lib/landing-preview";

export function LandingInteractive() {
  const [language, setLanguage] = React.useState<PreviewLanguage>("telugu");
  const [voicesReady, setVoicesReady] = React.useState(false);
  const [hasVoice, setHasVoice] = React.useState(false);
  const [playing, setPlaying] = React.useState(false);
  const [message, setMessage] = React.useState("");
  const current = React.useRef<SpeechSynthesisUtterance | null>(null);
  const sample = PREVIEW_SAMPLES[language];

  const stop = React.useCallback(() => {
    const utterance = current.current;
    current.current = null;
    if (utterance) {
      utterance.onend = null;
      utterance.onerror = null;
      if (typeof window !== "undefined" && "speechSynthesis" in window) window.speechSynthesis.cancel();
    }
    setPlaying(false);
  }, []);

  React.useEffect(() => {
    if (!("speechSynthesis" in window) || !("SpeechSynthesisUtterance" in window)) {
      setVoicesReady(true);
      setHasVoice(false);
      return;
    }
    const synth = window.speechSynthesis;
    const refresh = () => {
      setHasVoice(Boolean(pickLocalVoice(synth.getVoices(), sample.locale)));
      setVoicesReady(true);
    };
    refresh();
    synth.addEventListener("voiceschanged", refresh);
    return () => synth.removeEventListener("voiceschanged", refresh);
  }, [sample.locale]);

  React.useEffect(() => () => {
    if (current.current && "speechSynthesis" in window) {
      current.current.onend = null;
      current.current.onerror = null;
      window.speechSynthesis.cancel();
    }
    current.current = null;
  }, []);

  function selectLanguage(next: PreviewLanguage) {
    stop();
    setMessage("");
    setLanguage(next);
  }

  function play() {
    if (playing) { stop(); return; }
    if (!("speechSynthesis" in window) || !("SpeechSynthesisUtterance" in window)) return;
    const localVoice = pickLocalVoice(window.speechSynthesis.getVoices(), sample.locale);
    if (!localVoice) {
      setMessage("This device has no matching offline voice. The text example is still available.");
      return;
    }
    setMessage("");
    const utterance = new SpeechSynthesisUtterance(sample.reply);
    utterance.voice = localVoice;
    utterance.lang = localVoice.lang;
    utterance.rate = 0.95;
    current.current = utterance;
    utterance.onstart = () => { if (current.current === utterance) setPlaying(true); };
    utterance.onend = () => { if (current.current === utterance) { current.current = null; setPlaying(false); } };
    utterance.onerror = () => {
      if (current.current !== utterance) return;
      current.current = null;
      setPlaying(false);
      setMessage("Could not play the device voice. You can read the example below.");
    };
    try {
      // Set this while queued too, so a second click cancels rather than duplicates.
      setPlaying(true);
      window.speechSynthesis.speak(utterance);
    } catch {
      current.current = null;
      setPlaying(false);
      setMessage("This device cannot play the selected voice.");
    }
  }

  return (
    <section className="min-w-0 rounded-2xl bg-[#161f2b] px-5 py-6 text-white sm:px-8 sm:py-8" aria-label="Sample conversation">
      <header className="flex items-center gap-3">
        <AudioLines size={26} className="shrink-0 text-[#ffd348]" />
        <h2 className="font-display text-xl font-medium">Example call · Clothing store</h2>
      </header>
      <div className="mt-6 flex flex-wrap gap-x-4 gap-y-2 border-b border-white/15" role="group" aria-label="Choose example language">
        {(Object.keys(PREVIEW_SAMPLES) as PreviewLanguage[]).map(key => (
          <button key={key} type="button" aria-pressed={key === language} onClick={() => selectLanguage(key)}
            className="min-h-10 border-b-2 border-transparent pb-2 text-sm text-[#b9c5d4] hover:text-white aria-pressed:border-[#ffd348] aria-pressed:text-[#ffd348]">
            {PREVIEW_SAMPLES[key].label}
          </button>
        ))}
      </div>
      <div className="my-6 space-y-5 text-base leading-7" aria-live="polite">
        {[
          ["Agent", sample.assistant],
          ["Customer", sample.customer],
          ["Agent", sample.reply],
        ].map(([speaker, text], index) => (
          <div key={index} className="grid gap-1 sm:grid-cols-[85px_1fr] sm:gap-3">
            <span className={speaker === "Agent" ? "text-sm text-[#ffd348]" : "text-sm text-[#b9c5d4]"}>{speaker}</span>
            <p lang={sample.locale} className={sample.locale === "te-IN" ? "font-[family-name:var(--font-telugu)]" : sample.locale === "hi-IN" ? "font-[family-name:var(--font-devanagari)]" : ""}>{text}</p>
          </div>
        ))}
      </div>
      <div className="flex flex-wrap items-center gap-3 border-t border-white/15 pt-5">
        <button type="button" onClick={play} disabled={!hasVoice && !playing}
          className="inline-flex min-h-11 items-center gap-2 rounded-lg bg-[#ffd348] px-3 text-sm font-semibold text-[#161f2b] disabled:opacity-60">
          {playing ? <Square size={16} /> : <Play size={16} />} {playing ? "Stop preview" : "Hear the reply"}
        </button>
        <p role="status" className="max-w-[230px] text-xs leading-5 text-[#b9c5d4]">
          {message || (!voicesReady ? "Checking offline device voices…" : hasVoice ? "Plays using your device’s offline voice." : "No matching offline voice on this device.")}
        </p>
      </div>
    </section>
  );
}
