"use client";

import { useEffect, useRef } from "react";

// The same wave envelope is used for the instant SVG and the glass rendering.
const wave = [18, 36, 54, 40, 72, 92, 68, 108, 124, 90, 64, 84, 52, 40, 56, 32, 16];

export function VoiceSculpture({ playing }: { playing: boolean }) {
  const root = useRef<HTMLDivElement>(null);
  useEffect(() => {
    const box = root.current;
    if (!box) return;
    const preference = window.matchMedia("(prefers-reduced-motion: reduce)");
    let visible = false;
    let disposed = false;
    let stop: (() => void) | undefined;
    let loading = false;

    async function update() {
      if (disposed || !visible || document.hidden || preference.matches) {
        stop?.();
        stop = undefined;
      } else if (!loading && !stop && box && window.WebGL2RenderingContext) {
        loading = true;
        try {
          const { mountWave } = await import("./wave-scene");
          if (!disposed && visible && !document.hidden && !preference.matches) {
            stop = mountWave(box, wave);
          }
        } catch {
          // WebGL may be disabled or the optional chunk may be unavailable.
          // The inline wave and language controls remain usable.
        } finally {
          loading = false;
        }
      }
    }
    const observer = new IntersectionObserver(([entry]) => {
      visible = Boolean(entry?.isIntersecting);
      void update();
    });
    observer.observe(box);
    preference.addEventListener("change", update);
    document.addEventListener("visibilitychange", update);
    return () => {
      disposed = true;
      preference.removeEventListener("change", update);
      document.removeEventListener("visibilitychange", update);
      observer.disconnect();
      stop?.();
    };
  }, []);

  return (
    <div ref={root} aria-hidden="true" className="voice-sculpture" data-speaking={playing}>
      <svg viewBox="0 0 600 300" className="h-full w-full">
        <defs>
          <linearGradient id="voice-edge" x1="0%" y1="0%" x2="70%" y2="100%">
            <stop stopColor="#fff9da" /><stop offset=".35" stopColor="#ffd60a" />
            <stop offset=".65" stopColor="#af630c" /><stop offset="1" stopColor="#ffdf65" />
          </linearGradient>
        </defs>
        <g transform="rotate(-7 300 150)" stroke="url(#voice-edge)" fill="url(#voice-edge)" fillOpacity=".16">
          {wave.map((h, i) => <rect key={i} x={32+i*31} y={150-h} width="40" height={2*h} rx="20" strokeWidth="2"/>)}
        </g>
      </svg>
    </div>
  );
}
