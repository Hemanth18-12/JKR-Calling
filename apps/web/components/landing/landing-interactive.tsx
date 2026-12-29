"use client";

import * as React from "react";
import { AudioLines, MessageCircle, Mic, Play, Square } from "lucide-react";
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
    const utterance = new SpeechSynthesisUtterance(sample.assistant);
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
    <section className="overflow-hidden rounded-3xl border border-border bg-surface shadow-xl shadow-black/5">
      <header className="flex items-center justify-between gap-2 border-b border-border bg-surface-raised/40 p-4 sm:p-5">
        <div className="flex items-center gap-3">
          <div className="flex h-10 w-10 items-center justify-center rounded-xl bg-primary/15 text-primary"><AudioLines className="h-5 w-5" /></div>
          <div><h2 className="text-sm font-semibold">Voice conversation preview</h2><p className="text-xs text-muted-foreground">Example only · no call is placed</p></div>
        </div>
        <span className="rounded-full border border-border px-2.5 py-1 text-[11px] text-muted-foreground">Demo</span>
      </header>
      <div className="p-4 sm:p-5">
        <div className="flex gap-1 overflow-x-auto rounded-xl border border-border bg-background p-1" aria-label="Choose example language">
          {(Object.keys(PREVIEW_SAMPLES) as PreviewLanguage[]).map(key => <button key={key} type="button" aria-pressed={key === language} onClick={() => selectLanguage(key)} className={`min-w-0 flex-1 rounded-lg px-2 py-2.5 text-xs font-medium transition-colors sm:text-sm ${key === language ? "bg-primary text-primary-foreground" : "text-muted-foreground hover:bg-surface-raised"}`}>{PREVIEW_SAMPLES[key].label}</button>)}
        </div>
        <div className="mt-5 space-y-3">
          <div className="flex items-start gap-2">
            <span className="mt-1 flex h-7 w-7 shrink-0 items-center justify-center rounded-full bg-primary/10 text-primary"><Mic className="h-4 w-4" /></span>
            <div className="rounded-2xl rounded-tl-sm border border-border bg-surface-raised/70 px-3 py-3">
              <p className="mb-1 text-xs font-semibold text-muted-foreground">AI assistant</p>
              <p className="text-sm leading-relaxed" lang={sample.locale}>{sample.assistant}</p>
            </div>
          </div>
          <div className="flex items-start justify-end gap-2">
            <div className="rounded-2xl rounded-tr-sm border border-primary/25 bg-primary/10 px-3 py-3">
              <p className="mb-1 text-xs font-semibold text-muted-foreground">Customer</p>
              <p className="text-sm leading-relaxed" lang={sample.locale}>{sample.customer}</p>
            </div>
            <span className="mt-1 flex h-7 w-7 shrink-0 items-center justify-center rounded-full bg-surface-raised text-muted-foreground"><MessageCircle className="h-4 w-4" /></span>
          </div>
        </div>
        <div className="mt-5 flex min-h-[76px] flex-col justify-center gap-2 border-t border-border pt-4">
          <button type="button" onClick={play} disabled={!hasVoice && !playing} className="flex w-fit items-center gap-2 rounded-lg border border-border bg-surface-raised px-3 py-2 text-sm font-medium transition-colors hover:border-primary disabled:cursor-not-allowed disabled:opacity-60">
            {playing ? <Square className="h-4 w-4" /> : <Play className="h-4 w-4" />} {playing ? "Stop preview" : "Listen on device"}
          </button>
          <p role="status" className="text-xs leading-relaxed text-muted-foreground">
            {message || (!voicesReady ? "Checking offline device voices…" : hasVoice ? "Uses your device’s local voice, not the live telephone AI voice." : "No matching offline voice is installed on this device. Read the example above.")}
          </p>
        </div>
      </div>
    </section>
  );
}
