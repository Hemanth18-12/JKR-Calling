"use client";

import * as React from "react";
import { type CallDetail as CallDetailType, type ToolExecutionOut, CALL_STATUS_VARIANT, TOOL_NAME_LABELS } from "@jkr/contracts";
import { Badge, Card, CardContent, CardDescription, CardHeader, CardTitle } from "@jkr/ui";
import { AlertCircle, AudioLines, Clock, Gauge, MessageSquare, Mic, Phone, Wrench } from "lucide-react";
import { BackButton } from "./back-button";
import { formatDuration, inputStatusLabel, languageLabel, summarizeCall, summarizeLatency } from "@/lib/call-diagnostics";

function speakerLabel(speaker: string): string {
  if (speaker === "agent") return "AI assistant";
  if (speaker === "customer") return "Customer";
  return speaker.replace(/_/g, " ");
}

function Metric({ label, value }: { label: string; value: number | null }) {
  return (
    <div className="flex items-center justify-between gap-3 border-b border-border/60 py-2.5 last:border-0">
      <span className="text-xs text-muted-foreground">{label}</span>
      <span className="shrink-0 text-sm font-semibold tabular-nums">{value === null ? "Not measured" : `${value} ms`}</span>
    </div>
  );
}

export function CallDetail({ call, toolExecutions, workspaceId }: { call: CallDetailType; toolExecutions: ToolExecutionOut[]; workspaceId: string }) {
  const info = summarizeCall(call);
  const latency = summarizeLatency(call.latency_metrics);
  const [audioFailed, setAudioFailed] = React.useState(false);
  const recordingSrc = call.is_mock === false && call.recording_url
    ? `/api/v1/calls/${encodeURIComponent(call.call_id)}/recording?workspace_id=${encodeURIComponent(workspaceId)}`
    : null;
  const noCustomer = info.customerCount === 0;
  const diagnostics = call.audio_input_diagnostics ?? [];

  React.useEffect(() => { setAudioFailed(false); }, [recordingSrc]);

  return (
    <div className="mx-auto max-w-6xl space-y-5">
      <header className="space-y-3">
        <BackButton fallbackHref="/app/calls" label="All calls" />
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div>
            <h1 className="font-display text-2xl font-bold tracking-tight sm:text-3xl">Call details</h1>
            <p className="mt-1 text-sm text-muted-foreground capitalize">{call.direction.replace(/_/g, " ")} call · {call.call_id.slice(0, 8)}</p>
          </div>
          <div className="flex flex-wrap items-center gap-2">
            {call.is_mock !== undefined && <Badge variant="outline">{call.is_mock ? "Mock test" : "Phone call"}</Badge>}
            <Badge variant={CALL_STATUS_VARIANT[call.status] ?? "secondary"} className="capitalize">{call.status.replace(/_/g, " ")}</Badge>
          </div>
        </div>
      </header>

      <section className="grid grid-cols-2 gap-3 lg:grid-cols-4">
        {[
          { label: "Duration", value: formatDuration(call.duration_seconds), icon: Clock },
          { label: "Call language", value: languageLabel(call.language), icon: Phone },
          { label: "Assistant turns", value: info.assistantCount, icon: MessageSquare },
          { label: "Customer turns", value: info.customerCount, icon: Mic },
        ].map(({ label, value, icon: Icon }) => (
          <div key={label} className="min-w-0 rounded-xl border border-border bg-surface p-3.5 sm:p-4">
            <div className="flex items-center gap-2 text-xs text-muted-foreground"><Icon className="h-4 w-4 shrink-0" />{label}</div>
            <div className="mt-3 break-words text-lg font-semibold tabular-nums sm:text-xl">{value}</div>
          </div>
        ))}
      </section>

      {noCustomer && (
        <div role="status" className="flex gap-3 rounded-xl border border-amber-500/30 bg-amber-500/5 p-4">
          <AlertCircle className="mt-0.5 h-5 w-5 shrink-0 text-amber-500" />
          <div className="min-w-0 space-y-1">
            <h2 className="text-sm font-semibold">{info.status}</h2>
            <p className="text-sm leading-relaxed text-muted-foreground">{info.summary}</p>
            {info.latestInput && <p className="text-sm font-medium">Latest input check: {inputStatusLabel(info.latestInput.status)}</p>}
          </div>
        </div>
      )}

      <div className="grid items-start gap-5 lg:grid-cols-[minmax(0,1.65fr)_minmax(0,1fr)]">
        <div className="min-w-0 space-y-5">
          <Card>
            <CardHeader className="flex flex-row items-start justify-between gap-2">
              <div><CardTitle className="text-base">Conversation transcript</CardTitle><CardDescription>Actual recorded text, in turn order.</CardDescription></div>
              <Badge variant="outline" className="shrink-0">{call.turns.length} turns</Badge>
            </CardHeader>
            <CardContent className="space-y-4">
              {!call.turns.length ? <div className="rounded-lg border border-dashed border-border p-6 text-center text-sm text-muted-foreground">No conversation recorded.</div> :
                call.turns.map(turn => (
                  <div className={`flex ${turn.speaker === "customer" ? "justify-end" : "justify-start"}`} key={turn.turn_ref}>
                    <div className={`max-w-[94%] rounded-2xl border px-4 py-3 sm:max-w-[85%] ${turn.speaker === "customer" ? "border-primary/30 bg-primary/10 rounded-br-sm" : "border-border bg-surface-raised rounded-bl-sm"}`}>
                      <div className="mb-1 flex flex-wrap items-center gap-x-2 gap-y-1 text-xs">
                        <span className="font-semibold">{speakerLabel(turn.speaker)}</span>
                        {turn.language && <span className="text-muted-foreground">{languageLabel(turn.language)}</span>}
                        {turn.is_interrupted && <Badge variant="warning">Interrupted</Badge>}
                      </div>
                      <p lang={turn.language ?? undefined} className="whitespace-pre-wrap break-words text-sm leading-relaxed">{turn.text}</p>
                    </div>
                  </div>
                ))}
            </CardContent>
          </Card>

          <Card>
            <CardHeader>
              <CardTitle className="flex items-center gap-2 text-base"><AudioLines className="h-4 w-4 text-primary" /> Archived audio</CardTitle>
              <CardDescription>Only stored audio is available; no generated playback.</CardDescription>
            </CardHeader>
            <CardContent>
              {recordingSrc && !audioFailed ? (
                <div className="space-y-2">
                  {/* Native controls track actual media, rather than a simulated playback timer. */}
                  <audio className="w-full" controls preload="none" src={recordingSrc} onError={() => setAudioFailed(true)} aria-label="Play archived call audio" />
                  <p className="text-xs text-muted-foreground">Legacy archives may contain test audio; verify against the transcript.</p>
                </div>
              ) : (
                <p className="rounded-lg border border-dashed border-border p-4 text-sm text-muted-foreground">
                  {audioFailed ? "Archived audio could not be loaded." : call.is_mock ? "No real recording for this simulated call." : "No real recording archive is available for this call."}
                </p>
              )}
            </CardContent>
          </Card>
          {toolExecutions.length > 0 && (
            <Card>
              <CardHeader><CardTitle className="flex items-center gap-2 text-base"><Wrench className="h-4 w-4 text-primary" /> Tool activity</CardTitle></CardHeader>
              <CardContent className="space-y-2">
                {toolExecutions.map(e => <div key={e.id} className="flex items-center justify-between gap-3 rounded-lg border border-border p-3 text-sm">
                  <span>{TOOL_NAME_LABELS[e.tool_name] ?? e.tool_name}</span>
                  <Badge variant={e.status === "succeeded" ? "success" : e.status === "failed" ? "danger" : "secondary"}>{e.status}</Badge>
                </div>)}
              </CardContent>
            </Card>
          )}
        </div>

        <aside className="min-w-0 space-y-5">
          <Card>
            <CardHeader>
              <CardTitle className="flex items-center gap-2 text-base"><Mic className="h-4 w-4 text-primary" /> Listening diagnostics</CardTitle>
              <CardDescription>Recorded input checks from the call backend.</CardDescription>
            </CardHeader>
            <CardContent className="space-y-3">
              {diagnostics.length ? diagnostics.map((d, i) => (
                <div key={`${d.recorded_at}-${i}`} className="flex items-start gap-2 rounded-lg border border-border p-2.5 text-sm">
                  <span className={`mt-1.5 h-2 w-2 shrink-0 rounded-full ${d.status === "recognized" ? "bg-emerald-500" : "bg-amber-500"}`} />
                  <span>
                    {inputStatusLabel(d.status)}
                    {d.language_code && <> · {languageLabel(d.language_code)}</>}
                    {d.provider_http_status && <> · HTTP {d.provider_http_status}</>}
                    {d.failure_type && <> · {d.failure_type}</>}
                  </span>
                </div>
              )) : <p className="text-sm text-muted-foreground">No audio input checks recorded. Listening quality cannot be verified from this call.</p>}
              {call.end_reason && <p className="text-xs text-muted-foreground">End reason: {call.end_reason.replace(/_/g, " ")}</p>}
            </CardContent>
          </Card>
          <Card>
            <CardHeader>
              <div className="flex flex-wrap items-center justify-between gap-2">
                <CardTitle className="flex items-center gap-2 text-base"><Gauge className="h-4 w-4 text-primary" /> Backend timing</CardTitle>
                <Badge variant="outline">{latency.kind}</Badge>
              </div>
              <CardDescription>Stage averages use independent samples. First media measures server output. Handset timing requires a separate measurement.</CardDescription>
            </CardHeader>
            <CardContent>
              {latency.greeting !== null && <Metric label="Answer webhook to greeting" value={latency.greeting} />}
              {latency.onset !== null && <Metric label="Speech end to first media" value={latency.onset} />}
              {latency.onsetSamples > 0 && <div className="rounded-lg bg-surface-raised p-2">
                <p className="text-xs font-semibold">Server onset · {latency.onsetSamples} turn samples</p>
                <Metric label="Median" value={latency.onsetP50} />
                <Metric label="95th percentile" value={latency.onsetP95} />
                {latency.onsetSamples < 20 && <p className="text-xs text-muted-foreground">With fewer than 20 samples, p95 is the slowest observed turn.</p>}
              </div>}
              <Metric label="Handset response onset" value={latency.handset} />
              {latency.media !== null && <Metric label="Committed turn to first media" value={latency.media} />}
              {(!call.voice_timings?.length || latency.fetch !== null) && <Metric label="Audio retrieval" value={latency.fetch} />}
              <Metric label="Speech recognition" value={latency.stt} />
              {latency.endpoint !== null && <Metric label="Speech end to endpoint" value={latency.endpoint} />}
              {latency.streamFinalize !== null && <Metric label="Streaming STT finalization" value={latency.streamFinalize} />}
              {latency.firstToken !== null && <Metric label="First reply token" value={latency.firstToken} />}
              <Metric label="Reply generation" value={latency.llm} />
              <Metric label="Speech synthesis" value={latency.tts} />
              {latency.firstAudio !== null && <Metric label="Streaming first audio" value={latency.firstAudio} />}
              <Metric label="Backend turn total" value={latency.total} />
              {!!call.voice_timings?.length && <details className="col-span-full min-w-0">
                <summary className="cursor-pointer text-sm font-medium">Voice settings and turn timings</summary>
                <dl className="my-3 grid gap-1 text-xs">
                  {Object.entries(call.voice_timings[0]?.config ?? {}).map(([key, value]) => (
                    <div className="flex justify-between gap-3" key={key}>
                      <dt className="capitalize">{key.replaceAll("_", " ")}</dt><dd className="break-all">{value}</dd>
                    </div>
                  ))}
                </dl>
                {call.voice_timings.map(({ turn, stages }, index) => (
                  <details key={index} className="border-t py-2 text-xs">
                    <summary className="cursor-pointer capitalize">{turn}</summary>
                    {Object.entries(stages).map(([key, values]) => (
                      <div className="mt-1 flex justify-between gap-2" key={key}>
                        <span className="capitalize">{key.replaceAll("_", " ")}</span>
                        <span className="tabular-nums">{values.join(", ")} ms</span>
                      </div>
                    ))}
                  </details>
                ))}
              </details>}
            </CardContent>
          </Card>
          <Card>
            <CardHeader><CardTitle className="text-base">Recorded outcome</CardTitle><CardDescription>Based on stored call results; not a new AI analysis.</CardDescription></CardHeader>
            <CardContent className="space-y-3">
              {call.outcome ? <>
                <div className="flex flex-wrap gap-2">
                  <Badge variant="outline" className="capitalize">{call.outcome.category.replace(/_/g, " ")}</Badge>
                  {call.outcome.lead_score && !noCustomer && <Badge variant={call.outcome.lead_score === "hot" ? "success" : "secondary"}>Lead: {call.outcome.lead_score}</Badge>}
                </div>
                {noCustomer && <p className="text-sm text-muted-foreground">No customer transcript; lead qualification is not verified.</p>}
                {!noCustomer && call.outcome.score_reasons.length > 0 && <ul className="list-disc space-y-1 pl-4 text-sm text-muted-foreground">{call.outcome.score_reasons.map((reason, i) => <li key={i}>{reason}</li>)}</ul>}
              </> : <p className="text-sm text-muted-foreground">No outcome has been saved.</p>}
            </CardContent>
          </Card>
        </aside>
      </div>
    </div>
  );
}
