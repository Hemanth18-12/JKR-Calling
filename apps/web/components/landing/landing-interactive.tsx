"use client";

import * as React from "react";
import { VoiceSculpture } from "./voice-sculpture";
import { Play, Square } from "lucide-react";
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
    <section id="demo" tabIndex={-1} className="voice-demo min-w-0 rounded-[24px] p-4 sm:p-6" aria-label="Sample conversation">
      <header className="flex items-center justify-between gap-2">
        <h2 className="font-display text-xl font-medium tracking-tight">Try a sample call</h2>
        <span className="text-xs text-muted-foreground">Clothing store</span>
      </header>
      <VoiceSculpture playing={playing} />
      <div className="flex flex-wrap gap-1 rounded-xl border border-border bg-background/70 p-1" role="group" aria-label="Choose example language">
        {(Object.keys(PREVIEW_SAMPLES) as PreviewLanguage[]).map(key => (
          <button key={key} type="button" aria-pressed={key === language} onClick={() => selectLanguage(key)}
            className="min-h-11 flex-1 whitespace-nowrap rounded-lg px-2 text-xs font-semibold text-muted-foreground hover:text-foreground aria-pressed:bg-primary/15 aria-pressed:text-primary">
            {PREVIEW_SAMPLES[key].label}
          </button>
        ))}
      </div>
      <div className="my-5 space-y-3 text-sm leading-6" aria-live="polite">
        {[
          ["Agent", sample.assistant],
          ["Customer", sample.customer],
          ["Agent", sample.reply],
        ].map(([speaker, text], index) => (
          <div key={index} className={speaker === "Agent" ? "mr-5 rounded-2xl rounded-bl-sm bg-primary/[.07] px-4 py-2" : "ml-auto w-fit max-w-[90%] rounded-2xl rounded-br-sm bg-surface-raised px-4 py-2"}>
            <span className={speaker === "Agent" ? "text-xs font-semibold leading-6 text-primary" : "text-xs leading-6 text-muted-foreground"}>{speaker}</span>
            <p lang={sample.locale} className={sample.locale === "te-IN" ? "font-[family-name:var(--font-telugu)]" : sample.locale === "hi-IN" ? "font-[family-name:var(--font-devanagari)]" : ""}>{text}</p>
          </div>
        ))}
      </div>
      <div className="flex flex-wrap items-center gap-4 border-t border-border pt-4">
        <button type="button" onClick={play} disabled={!hasVoice && !playing}
          className="inline-flex min-h-11 items-center gap-2 rounded-lg border border-border bg-surface-raised px-4 text-sm font-semibold disabled:text-muted-foreground">
          {playing ? <Square size={16} /> : <Play size={16} />} {playing ? "Stop preview" : "Hear the reply"}
        </button>
        <p role="status" className="min-w-[128px] flex-1 text-xs leading-5 text-muted-foreground">
          {message || (!voicesReady ? "Checking offline device voices…" : hasVoice ? "Plays using your device’s offline voice." : "No matching offline voice on this device.")}
        </p>
      </div>
    </section>
  );
}
