"use client";

import * as React from "react";
import { motion } from "framer-motion";
import type { BusinessOverview, CallAnalytics, ConversationQuality, ProviderAnalytics } from "@jkr/contracts";
import { Badge, Card, CardContent, CardDescription, CardHeader, CardTitle } from "@jkr/ui";
import { Globe2, Languages, MapPin, MessageSquareDashed, ShieldCheck, Sparkles, TrendingUp } from "lucide-react";

function Stat({ label, value }: { label: string; value: string | number }) {
  return (
    <Card className="card-3d transition-all duration-200 hover:-translate-y-0.5 hover:border-primary/40">
      <CardHeader className="pb-2">
        <CardDescription>{label}</CardDescription>
      </CardHeader>
      <CardContent>
        <p className="text-2xl font-semibold tabular-nums text-foreground">{value}</p>
      </CardContent>
    </Card>
  );
}

function Bar({ label, count, max, color = "bg-primary" }: { label: string; count: number; max: number; color?: string }) {
  const pct = max > 0 ? Math.round((count / max) * 100) : 0;
  return (
    <div>
      <div className="mb-1 flex items-center justify-between text-xs">
        <span className="capitalize text-muted-foreground">{label.replace(/_/g, " ")}</span>
        <span className="tabular-nums font-medium text-foreground">{count} ({pct}%)</span>
      </div>
      <div className="h-2 rounded-full bg-surface-raised overflow-hidden">
        <motion.div
          initial={{ width: 0 }}
          animate={{ width: `${pct}%` }}
          transition={{ duration: 0.65, ease: [0.16, 1, 0.3, 1] }}
          className={`h-2 rounded-full ${color}`}
        />
      </div>
    </div>
  );
}

function formatPct(value: number | null): string {
  return value === null ? "N/A" : `${Math.round(value * 100)}%`;
}

export function AnalyticsDashboard({
  overview, calls, quality, providers,
}: {
  overview: BusinessOverview; calls: CallAnalytics; quality: ConversationQuality; providers: ProviderAnalytics;
}) {
  const maxFunnel = Math.max(1, ...calls.funnel.map((f) => f.count));
  const maxOutcome = Math.max(1, ...calls.outcome_breakdown.map((o) => o.count));

  return (
    <div className="space-y-6">
      {/* High-level metrics */}
      <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
        <Stat label="Total calls" value={overview.total_calls} />
        <Stat label="Connect rate" value={formatPct(overview.connect_rate)} />
        <Stat label="Appointments booked" value={overview.appointments_booked} />
        <Stat label="Contacts reached" value={overview.contacts_reached} />
        <Stat label="Active campaigns" value={overview.active_campaigns} />
        <Stat label="Pending handoffs" value={overview.pending_handoffs} />
        <Stat label="Avg call duration" value={calls.avg_duration_seconds !== null ? `${calls.avg_duration_seconds}s` : "N/A"} />
        <Stat label="Revenue" value={`₹${(overview.revenue_paise / 100).toLocaleString("en-IN")}`} />
      </div>

      <div className="grid gap-6 lg:grid-cols-2">
        {/* Funnel */}
        <Card id="tour-analytics-kpi">
          <CardHeader>
            <CardTitle>Conversion Funnel</CardTitle>
            <CardDescription>Dialed → connected → qualified → appointment booked</CardDescription>
          </CardHeader>
          <CardContent className="space-y-3">
            {calls.funnel.map((f) => (
              <Bar key={f.stage} label={f.stage} count={f.count} max={maxFunnel} />
            ))}
          </CardContent>
        </Card>

        {/* Outcomes */}
        <Card>
          <CardHeader>
            <CardTitle>Outcomes Breakdown</CardTitle>
            <CardDescription>{calls.mock_call_count} mock · {calls.real_call_count} real</CardDescription>
          </CardHeader>
          <CardContent className="space-y-3">
            {calls.outcome_breakdown.length === 0 ? (
              <p className="text-xs text-muted-foreground">No outcomes yet.</p>
            ) : (
              calls.outcome_breakdown.map((o) => (
                <Bar key={o.key} label={o.key} count={o.count} max={maxOutcome} color="bg-amber-400" />
              ))
            )}
          </CardContent>
        </Card>
      </div>

      {/* Regional breakdown is intentionally empty until the analytics API returns real aggregates */}
      <Card id="tour-analytics-regional" className="border-border">
        <CardHeader className="pb-3">
          <div className="flex items-center justify-between gap-2">
            <div>
              <CardTitle className="text-base font-semibold flex items-center gap-2">
                <MapPin className="h-4 w-4 text-primary" /> Regional Performance &amp; Language View (India)
              </CardTitle>
              <CardDescription className="text-xs">
                Real per-state telecom circle aggregation is not yet exposed by the analytics API. Showing no placeholder figures.
              </CardDescription>
            </div>
            <Badge variant="outline" className="text-xs">Awaiting live data</Badge>
          </div>
        </CardHeader>
        <CardContent>
          <p className="rounded-lg border border-dashed border-border p-4 text-xs text-muted-foreground">
            Regional pickup rates and conversion breakdowns will appear here once circle-prefix aggregation is added to the backend analytics service.
          </p>
        </CardContent>
      </Card>

      <div className="grid gap-6 lg:grid-cols-3">
        {/* Quality Summary (real DB metrics) */}
        <Card>
          <CardHeader className="pb-3">
            <CardTitle className="text-sm font-semibold flex items-center gap-1.5">
              <Sparkles className="h-4 w-4 text-primary" /> Conversation Quality
            </CardTitle>
            <CardDescription className="text-xs">
              {quality.calls_evaluated} evaluated call{quality.calls_evaluated === 1 ? "" : "s"}
            </CardDescription>
          </CardHeader>
          <CardContent className="space-y-2.5 text-xs">
            <div className="flex items-center justify-between border-b border-border/60 pb-1.5">
              <span className="text-muted-foreground">Avg overall score</span>
              <span className="font-mono font-medium text-foreground">{quality.avg_overall_score ?? "N/A"}</span>
            </div>
            <div className="flex items-center justify-between border-b border-border/60 pb-1.5">
              <span className="text-muted-foreground">AI disclosure rate</span>
              <span className="font-mono font-medium text-foreground">{formatPct(quality.disclosure_present_rate)}</span>
            </div>
            <div className="flex items-center justify-between border-b border-border/60 pb-1.5">
              <span className="text-muted-foreground">Grounding score</span>
              <span className="font-mono font-medium text-foreground">{quality.avg_knowledge_grounding_score ?? "N/A"}</span>
            </div>
            <div className="flex items-center justify-between">
              <span className="text-muted-foreground">Needs human review</span>
              <span className="font-mono font-medium text-foreground">{formatPct(quality.needs_human_review_rate)}</span>
            </div>
          </CardContent>
        </Card>

        {/* Top Caller Objections */}
        <Card>
          <CardHeader className="pb-3">
            <CardTitle className="text-sm font-semibold flex items-center gap-1.5">
              <MessageSquareDashed className="h-4 w-4 text-amber-400" /> Top Caller Objections
            </CardTitle>
            <CardDescription className="text-xs">Clustered conversation barriers</CardDescription>
          </CardHeader>
          <CardContent>
            <p className="rounded-lg border border-dashed border-border p-4 text-xs text-muted-foreground">
              Objection clustering is not yet aggregated by the API. Check individual call transcripts for caller feedback.
            </p>
          </CardContent>
        </Card>

        {/* Provider Latency Health */}
        <Card id="tour-analytics-voice-health">
          <CardHeader className="pb-3">
            <CardTitle className="text-sm font-semibold">Telephony &amp; Voice Health</CardTitle>
            <CardDescription className="text-xs">Mean recorded stage duration (includes mock and live samples; open a call detail page to separate measured vs simulated)</CardDescription>
          </CardHeader>
          <CardContent className="space-y-3 text-xs">
            {providers.latency_by_stage.length === 0 ? (
              <p className="text-muted-foreground">No latency samples recorded yet.</p>
            ) : (
              providers.latency_by_stage.map((s) => (
                <div key={s.stage} className="flex items-center justify-between border-b border-border/60 pb-1.5">
                  <span className="text-muted-foreground capitalize">{s.stage.replace(/_/g, " ")} ({s.sample_count})</span>
                  <span className="font-mono font-medium text-foreground">{s.avg_duration_ms}ms avg</span>
                </div>
              ))
            )}
            <div className="flex flex-wrap gap-1.5 pt-1">
              {providers.account_health.map((a) => (
                <Badge key={`${a.kind}-${a.name}`} variant={a.status === "healthy" ? "success" : "secondary"} className="text-[10px]">
                  {a.kind}: {a.status}
                </Badge>
              ))}
            </div>
          </CardContent>
        </Card>
      </div>
    </div>
  );
}

