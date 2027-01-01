// Keep Three.js exclusive to the public hero. The editor uses the same waveform
// silhouette with low-cost CSS motion only during actual audio playback.
export function VoiceOrb({ isTyping = false, className = "" }: { isTyping?: boolean; className?: string }) {
  return (
    <div aria-hidden="true" className={`relative flex h-full w-full items-center justify-center gap-1.5 overflow-hidden ${className}`}>
      {[12, 26, 38, 21, 44, 64, 88, 58, 76, 48, 32, 40, 24, 12].map((height, i) => (
        <span key={i} style={{ height, animationDelay: `${i * -70}ms` }}
          className={`w-2 rounded-full border border-primary/50 bg-primary/25 ${isTyping ? "voice-preview-active" : ""}`} />
      ))}
    </div>
  );
}
