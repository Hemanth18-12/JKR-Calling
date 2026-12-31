"use client";

import type { UserOut } from "@jkr/contracts";
import { ApiClientError, type ProviderDiagnosticsReport, authApi, liveCallApi } from "@jkr/sdk";
import {
  Badge,
  Button,
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
  useToast,
} from "@jkr/ui";
import {
  Activity,
  AlertTriangle,
  ArrowLeft,
  ArrowRight,
  Check,
  CheckCircle2,
  Copy,
  Cpu,
  Database,
  LogOut,
  MessageSquare,
  PhoneCall,
  RefreshCw,
  Route,
  Server,
  ShieldAlert,
  ShieldCheck,
  Volume2,
  XCircle,
  Zap,
} from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import * as React from "react";

import {
  ALL_PROVIDER_STATUSES,
  buildRecommendations,
  circuitBadgeVariant,
  circuitStatusLabel,
  explainTwilioErrorCode,
  formatDiagnosticTimestamp,
  orderProviderCards,
  providerStatusBadge,
} from "@/lib/provider-diagnostics-helpers";

interface AdminProviderDiagnosticsProps {
  currentUser: UserOut;
  initialReport: ProviderDiagnosticsReport | null;
  initialError?: string | null;
  initialErrorStatus?: number | null;
}

function providerIcon(category: string, id: string) {
  const key = `${id} ${category}`.toLowerCase();
  if (key.includes("postgres") || key.includes("database")) {
    return <Database className="h-4 w-4 text-muted-foreground shrink-0" />;
  }
  if (key.includes("redis") || key.includes("runtime") || key.includes("render")) {
    return <Server className="h-4 w-4 text-muted-foreground shrink-0" />;
  }
  if (key.includes("twilio") && !key.includes("whatsapp")) {
    return <PhoneCall className="h-4 w-4 text-muted-foreground shrink-0" />;
  }
  if (key.includes("whatsapp")) {
    return <MessageSquare className="h-4 w-4 text-muted-foreground shrink-0" />;
  }
  if (key.includes("tts") || key.includes("sarvam_tts")) {
    return <Volume2 className="h-4 w-4 text-primary shrink-0" />;
  }
  if (key.includes("llm") || key.includes("openai")) {
    return <Cpu className="h-4 w-4 text-muted-foreground shrink-0" />;
  }
  return <Zap className="h-4 w-4 text-muted-foreground shrink-0" />;
}

export function AdminProviderDiagnostics({
  currentUser,
  initialReport,
  initialError = null,
  initialErrorStatus = null,
}: AdminProviderDiagnosticsProps) {
  const router = useRouter();
  const { toast } = useToast();

  const [report, setReport] = React.useState<ProviderDiagnosticsReport | null>(initialReport);
  const [error, setError] = React.useState<string | null>(initialError);
  const [errorStatus, setErrorStatus] = React.useState<number | null>(initialErrorStatus);
  const [running, setRunning] = React.useState(false);
  const [includeSarvamProbe, setIncludeSarvamProbe] = React.useState(false);
  const [copied, setCopied] = React.useState(false);
  const [lastRunAt, setLastRunAt] = React.useState<string | null>(null);

  const runDiagnostics = async () => {
    if (running) return;
    setRunning(true);
    setError(null);
    setErrorStatus(null);
    try {
      const next = await liveCallApi.adminProviderDiagnostics({
        probe: true,
        probeSarvamTts: includeSarvamProbe,
      });
      setReport(next);
      setLastRunAt(new Date().toLocaleTimeString());
      toast({
        title: "Diagnostics Complete",
        description: includeSarvamProbe
          ? "Live read-only probes plus optional 2-char Sarvam TTS check completed."
          : "Non-billable provider, WhatsApp, database, and Redis probes completed.",
        variant: "success",
      });
    } catch (err: unknown) {
      if (err instanceof ApiClientError) {
        setErrorStatus(err.status);
        if (err.status === 401) {
          setError("Your super-admin session expired. Sign in again to run diagnostics.");
        } else if (err.status === 403) {
          setError("Access restricted: Only the authorized platform super-admin account can run provider diagnostics.");
        } else if (err.status === 502 || err.status === 503 || err.status === 504) {
          setError(
            `Backend temporarily unavailable (HTTP ${err.status}). Render may be waking up from sleep — wait 15–30 seconds and retry.`
          );
        } else {
          setError(err.message || `Diagnostics request failed (HTTP ${err.status}).`);
        }
      } else {
        setError(err instanceof Error ? err.message : "Failed to run diagnostics.");
      }
      toast({
        title: "Diagnostics Failed",
        description: "See the alert banner below for details.",
        variant: "danger",
      });
    } finally {
      setRunning(false);
      setIncludeSarvamProbe(false);
    }
  };

  const handleCopyReport = async () => {
    if (!report) return;
    const text = JSON.stringify(report, null, 2);
    try {
      await navigator.clipboard.writeText(text);
    } catch {
      const textarea = document.createElement("textarea");
      textarea.value = text;
      textarea.style.position = "fixed";
      textarea.style.opacity = "0";
      document.body.appendChild(textarea);
      textarea.focus();
      textarea.select();
      try {
        if (!document.execCommand("copy")) throw new Error();
      } catch {
        toast({ title: "Copy failed", description: "Allow clipboard access and retry.", variant: "danger" });
        return;
      } finally {
        textarea.remove();
      }
    }
    setCopied(true);
    setTimeout(() => setCopied(false), 2000);
    toast({
      title: "Redacted Report Copied",
      description: "Safe JSON snapshot copied to clipboard (no secrets or full phone numbers).",
      variant: "success",
    });
  };

  const handleLogout = async () => {
    try {
      await authApi.logout();
    } finally {
      router.push("/admin/login");
    }
  };

  const recommendations = report ? buildRecommendations(report) : [];
  const criticalCount = recommendations.filter((r) => r.severity === "critical").length;
  const warningCount = recommendations.filter((r) => r.severity === "warning").length;
  const structuredCards = report ? orderProviderCards(report.providers) : [];
  const hasStructuredProviders = structuredCards.length > 0;

  const waMessages = (report?.probes?.twilio?.recent_messages ?? []).filter(
    (m) => m.channel === "whatsapp"
  );
  const wa63007Count = waMessages.filter((m) => String(m.error_code) === "63007").length;
  const contentTemplates = report?.probes?.twilio?.content_templates;
  const emptyContentTemplates = Array.isArray(contentTemplates) && contentTemplates.length === 0;

  return (
    <div className="min-h-screen bg-background text-foreground">
      {/* Sticky Top Navbar matching Admin Console */}
      <header className="sm:sticky top-0 z-30 border-b border-border/80 bg-surface/95 backdrop-blur-md px-4 sm:px-8 py-3.5">
        <div className="max-w-7xl mx-auto flex flex-wrap items-center justify-between gap-3">
          <div className="flex items-center gap-3 min-w-0">
            <div className="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl bg-gradient-to-br from-primary to-amber-600 shadow-md shadow-primary/20 border border-primary/30">
              <Activity className="h-5 w-5 text-black stroke-[2.5]" />
            </div>
            <div className="min-w-0">
              <div className="flex flex-wrap items-center gap-2">
                <span className="font-extrabold text-base tracking-tight text-foreground">
                  Provider Diagnostics
                </span>
                <Badge variant="default" className="text-[10px] py-0">
                  Super Admin
                </Badge>
                <Badge variant="outline" className="text-[10px] py-0 font-mono">
                  Redacted
                </Badge>
              </div>
              <p className="text-xs text-muted-foreground font-mono truncate">
                Signed in as <span className="text-primary font-semibold">{currentUser.email}</span>
              </p>
            </div>
          </div>

          <div className="flex flex-wrap items-center gap-2">
            <Link href="/admin">
              <Button variant="outline" size="sm" className="h-8 text-xs">
                <ArrowLeft className="h-3.5 w-3.5" />
                Admin Console
              </Button>
            </Link>
            <Link href="/app/dashboard">
              <Button variant="ghost" size="sm" className="h-8 text-xs text-muted-foreground hover:text-foreground">
                <Zap className="h-3.5 w-3.5 text-primary" />
                Open App
              </Button>
            </Link>
            <Button
              variant="ghost"
              size="sm"
              onClick={handleLogout}
              className="h-8 text-xs text-rose-400 hover:text-rose-300 hover:bg-rose-500/10"
            >
              <LogOut className="h-3.5 w-3.5" />
              Sign Out
            </Button>
          </div>
        </div>
      </header>

      <main className="max-w-7xl mx-auto p-4 sm:p-8 space-y-6">
        {/* Control Bar */}
        <Card className="border-primary/25 bg-gradient-to-br from-primary/5 via-surface to-surface">
          <CardContent className="p-5 flex flex-col lg:flex-row lg:items-center lg:justify-between gap-4">
            <div className="space-y-1.5 min-w-0">
              <div className="flex flex-wrap items-center gap-2">
                <h1 className="text-lg font-bold tracking-tight">Live Backend Readiness &amp; Quota Check</h1>
                {report && (
                  <Badge variant="outline" className="font-mono text-[11px]">
                    {report.env} · {report.git_commit ? report.git_commit.slice(0, 8) : "unknown"}
                  </Badge>
                )}
              </div>
              <p className="text-xs text-muted-foreground max-w-2xl">
                Runs securely through the authenticated super-admin session proxy using Render environment variables.
                No API keys, tokens, or full phone numbers are exposed. Zero phone calls or WhatsApp messages are sent.
              </p>
              <label className="inline-flex items-start sm:items-center gap-2 pt-1 text-xs text-muted-foreground cursor-pointer select-none">
                <input
                  type="checkbox"
                  checked={includeSarvamProbe}
                  onChange={(e) => setIncludeSarvamProbe(e.target.checked)}
                  className="mt-0.5 sm:mt-0 h-3.5 w-3.5 shrink-0 rounded border-border accent-primary"
                />
                <span>
                  Include opt-in 2-char Sarvam TTS check (<code className="font-mono text-[11px]">probe_sarvam_tts=true</code>,
                  uses ~2 chars of Sarvam credit — off by default)
                </span>
              </label>
            </div>

            <div className="flex flex-wrap items-center gap-2 shrink-0">
              <Button onClick={runDiagnostics} loading={running} size="sm" className="h-9 px-4">
                <RefreshCw className="h-3.5 w-3.5" />
                {report?.probe_executed ? "Re-run Diagnostics" : "Run Diagnostics"}
              </Button>
              <Button
                variant="outline"
                size="sm"
                onClick={handleCopyReport}
                disabled={!report}
                className="h-9 px-4"
              >
                {copied ? <Check className="h-3.5 w-3.5 text-emerald-400" /> : <Copy className="h-3.5 w-3.5" />}
                {copied ? "Copied" : "Copy Redacted Report"}
              </Button>
            </div>
          </CardContent>
        </Card>

        {/* Error Alert */}
        {error && (
          <Card className="border-rose-500/40 bg-rose-500/10">
            <CardContent className="p-4 flex flex-wrap items-start justify-between gap-3">
              <div className="flex items-start gap-2.5 text-sm text-rose-300 min-w-0">
                <ShieldAlert className="h-5 w-5 shrink-0 mt-0.5 text-rose-400" />
                <div className="min-w-0">
                  <p className="font-semibold">Diagnostics Unavailable</p>
                  <p className="text-xs text-rose-200/90 mt-0.5 break-words">{error}</p>
                </div>
              </div>
              {errorStatus === 401 && (
                <Link href="/admin/login">
                  <Button size="sm" variant="destructive">
                    Sign In Again
                  </Button>
                </Link>
              )}
            </CardContent>
          </Card>
        )}

        {error && report && <p role="alert" className="text-sm text-amber-300">
          Showing the previous snapshot. Verify the latest provider status before dialing.
        </p>}
        {/* Snapshot Summary Strip */}
        {report && (
          <div className="flex flex-wrap items-center justify-between gap-2 text-xs text-muted-foreground px-1">
            <div className="flex flex-wrap items-center gap-x-4 gap-y-1">
              <span>
                Mode:{" "}
                <strong className="text-foreground">
                  {report.probe_executed ? "Latest probe results" : "Config Snapshot (Click Run Diagnostics for live probes)"}
                </strong>
              </span>
              <span>
                Primary TTS: <strong className="text-primary">{report.runtime.configured_tts_provider}</strong>
              </span>
              <span>
                Transport: <strong className="text-foreground font-mono">{report.runtime.voice_transport}</strong>
              </span>
              {lastRunAt && (
                <span>
                  Last run: <strong className="text-foreground">{lastRunAt}</strong>
                </span>
              )}
            </div>
            <div className="flex flex-wrap items-center gap-2">
              {criticalCount > 0 && <Badge variant="danger">{criticalCount} critical</Badge>}
              {warningCount > 0 && <Badge variant="warning">{warningCount} warnings</Badge>}
              {criticalCount === 0 && warningCount === 0 && report.probe_executed && (
                <Badge variant="success">No reported blockers</Badge>
              )}
            </div>
          </div>
        )}

        {/* Routing Order Card */}
        {report?.routing && (
          <Card className="border-border/80 bg-surface">
            <CardHeader className="pb-2">
              <CardTitle className="text-sm flex items-center gap-2">
                <Route className="h-4 w-4 text-primary" />
                Configured provider order
              </CardTitle>
              <CardDescription className="text-xs">
                A configured route or successful model listing does not verify account credit, compatible language support or successful speech output. Confirm all three stages before dialing.
              </CardDescription>
            </CardHeader>
            <CardContent className="grid gap-3 md:grid-cols-3 text-xs">
              {[
                { label: "STT", order: report.routing.stt_order ?? [] },
                { label: "LLM", order: report.routing.llm_order ?? [] },
                { label: "TTS", order: report.routing.tts_order ?? [] },
              ].map((lane) => (
                <div
                  key={lane.label}
                  className="rounded-lg border border-border/70 bg-surface-raised/30 p-3 space-y-2 min-w-0"
                >
                  <div className="flex items-center justify-between gap-2">
                    <span className="font-semibold tracking-wide text-foreground">{lane.label}</span>
                    <Badge variant="outline" className="text-[10px] py-0 font-mono">
                      {lane.order.length} route{lane.order.length === 1 ? "" : "s"}
                    </Badge>
                  </div>
                  {lane.order.length === 0 ? (
                    <p className="text-muted-foreground font-mono">none</p>
                  ) : (
                    <div className="flex flex-wrap items-center gap-1.5">
                      {lane.order.map((provider, idx) => (
                        <React.Fragment key={`${lane.label}-${provider}-${idx}`}>
                          <span
                            className={`inline-flex items-center gap-1 rounded-md border px-2 py-0.5 font-mono text-[11px] ${
                              idx === 0
                                ? "border-primary/40 bg-primary/10 text-primary font-semibold"
                                : "border-border/70 bg-background/60 text-foreground/85"
                            }`}
                          >
                            <span className="text-[10px] text-muted-foreground">{idx + 1}.</span>
                            {provider}
                          </span>
                          {idx < lane.order.length - 1 && (
                            <ArrowRight className="h-3 w-3 text-muted-foreground shrink-0" />
                          )}
                        </React.Fragment>
                      ))}
                    </div>
                  )}
                </div>
              ))}
            </CardContent>
          </Card>
        )}

        {/* Structured Provider Health Matrix (preferred when backend returns report.providers) */}
        {report && hasStructuredProviders && (
          <section className="space-y-3">
            <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-2 px-1">
              <div>
                <h2 className="text-sm font-semibold text-foreground">
                  Provider &amp; Infrastructure Health ({structuredCards.length})
                </h2>
                <p className="text-xs text-muted-foreground">
                  Per-provider configuration, verification, model coverage, auth/quota state, circuit cooldown, and remediation.
                </p>
              </div>
              <div className="flex flex-wrap items-center gap-1.5">
                {ALL_PROVIDER_STATUSES.map((status) => {
                  const meta = providerStatusBadge(status);
                  return (
                    <Badge
                      key={status}
                      variant={meta.variant}
                      className={`text-[10px] py-0 px-2 ${meta.className}`}
                    >
                      {meta.label}
                    </Badge>
                  );
                })}
              </div>
            </div>

            <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-3">
              {structuredCards.map(({ id, displayName, reported, card }) => {
                const primary = reported && id === `${report.runtime.configured_tts_provider}_tts`;
                const badge = providerStatusBadge(card.status);
                const languages = card.supported_languages ?? [];
                return (
                  <Card
                    key={id}
                    className={`min-w-0 ${primary ? "border-primary/45 bg-surface" : "border-border/80 bg-surface"}`}
                  >
                    <CardHeader className="pb-2 space-y-2">
                      <div className="flex items-start justify-between gap-2">
                        <CardTitle className="text-sm flex items-center gap-1.5 min-w-0">
                          {providerIcon(card.category, id)}
                          <span className="break-words">{displayName.replace(/\s*\(primary\)/i, "")}</span>
                        </CardTitle>
                        <div className="flex flex-wrap items-center justify-end gap-1 shrink-0">
                          {primary && (
                            <Badge variant="default" className="text-[10px] py-0">
                              Primary
                            </Badge>
                          )}
                          <Badge variant="outline" className="text-[10px] py-0">
                            {card.category}
                          </Badge>
                        </div>
                      </div>
                      <div className="flex flex-wrap items-center gap-1.5">
                        <Badge variant={badge.variant} className={`text-[11px] ${badge.className}`}>
                          {badge.label}
                        </Badge>
                        <Badge variant="outline" className="text-[10px] py-0 font-mono">
                          {!reported ? "not reported" : card.configured ? "configured" : "missing config"}
                        </Badge>
                        <Badge variant="outline" className="text-[10px] py-0 font-mono">
                          {card.verified ? "verified" : "unverified"}
                        </Badge>
                      </div>
                    </CardHeader>
                    <CardContent className="space-y-2 text-xs">
                      <dl className="space-y-1 text-muted-foreground">
                        <div className="flex items-start justify-between gap-3">
                          <dt className="shrink-0">Active model</dt>
                          <dd className="font-mono text-foreground text-right break-all">
                            {card.active_model || "—"}
                          </dd>
                        </div>
                        <div className="flex items-start justify-between gap-3">
                          <dt className="shrink-0">Languages</dt>
                          <dd className="font-mono text-foreground text-right break-words">
                            {languages.length > 0 ? languages.join(", ") : "—"}
                          </dd>
                        </div>
                        <div className="flex items-start justify-between gap-3">
                          <dt className="shrink-0">Auth status</dt>
                          <dd className="font-mono text-foreground text-right break-words">
                            {card.auth_status || "—"}
                          </dd>
                        </div>
                        <div className="flex items-start justify-between gap-3">
                          <dt className="shrink-0">Quota status</dt>
                          <dd className="font-mono text-foreground text-right break-words">
                            {card.quota_status || "—"}
                          </dd>
                        </div>
                        <div className="flex items-start justify-between gap-3">
                          <dt className="shrink-0">Circuit</dt>
                          <dd className="font-mono text-foreground text-right break-words">
                            {card.circuit_state || "—"}
                            {card.cooldown_seconds && card.cooldown_seconds > 0
                              ? ` (${card.cooldown_seconds}s cooldown)`
                              : ""}
                          </dd>
                        </div>
                        <div className="flex items-start justify-between gap-3">
                          <dt className="shrink-0">Last HTTP</dt>
                          <dd className="font-mono text-foreground text-right">
                            {card.last_http_status ?? "—"}
                          </dd>
                        </div>
                        <div className="flex items-start justify-between gap-3">
                          <dt className="shrink-0">Last success</dt>
                          <dd className="font-mono text-foreground text-right break-words">
                            {formatDiagnosticTimestamp(card.last_success_at)}
                          </dd>
                        </div>
                        <div className="flex items-start justify-between gap-3">
                          <dt className="shrink-0">Last failure</dt>
                          <dd className="font-mono text-foreground text-right break-words">
                            {formatDiagnosticTimestamp(card.last_failure_at)}
                          </dd>
                        </div>
                      </dl>

                      {card.detail && (
                        <p className="text-[11px] text-foreground/85 border-t border-border/60 pt-2 break-words">
                          {card.detail}
                        </p>
                      )}
                      {card.remediation && (
                        <div className="rounded-md border border-amber-500/30 bg-amber-500/5 px-2.5 py-1.5 text-[11px] text-amber-200 break-words">
                          <span className="font-semibold text-amber-300">Remediation: </span>
                          {card.remediation}
                        </div>
                      )}
                    </CardContent>
                  </Card>
                );
              })}
            </div>
          </section>
        )}

        {/* Probe Telemetry Details when structured cards are active */}
        {report && hasStructuredProviders && report.probes && (
          <Card>
            <CardHeader className="pb-2">
              <CardTitle className="text-sm">Live Probe Telemetry (Non-Billable)</CardTitle>
              <CardDescription className="text-xs">
                Raw counts, target model availability, and probe latencies returned during the latest run.
              </CardDescription>
            </CardHeader>
            <CardContent className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3 text-xs">
              {[
                { label: "Inworld Voices", probe: report.probes.inworld_voices },
                { label: "Inworld Models", probe: report.probes.inworld_models },
                { label: "Groq Models", probe: report.probes.groq_models },
                { label: "Cartesia Voices", probe: report.probes.cartesia_voices },
                { label: "OpenAI Models", probe: report.probes.openai_models },
                { label: "Sarvam 2-char TTS", probe: report.probes.sarvam_tts_minimal },
              ]
                .filter((item) => item.probe)
                .map(({ label, probe }) => (
                  <div
                    key={label}
                    className="rounded-lg border border-border/70 bg-surface-raised/30 p-3 space-y-1 min-w-0"
                  >
                    <div className="flex items-center justify-between gap-2">
                      <span className="font-semibold text-foreground">{label}</span>
                      <Badge
                        variant={probe?.ok ? "success" : probe?.http_status === 429 ? "warning" : "danger"}
                        className="text-[10px] py-0"
                      >
                        {probe?.http_status ? `HTTP ${probe.http_status}` : probe?.ok ? "OK" : probe?.error_type ?? "ERR"}
                      </Badge>
                    </div>
                    {probe?.elapsed_ms !== undefined && (
                      <div className="flex justify-between text-muted-foreground">
                        <span>Latency</span>
                        <span className="font-mono text-foreground">{probe.elapsed_ms} ms</span>
                      </div>
                    )}
                    {probe?.model_count !== undefined && (
                      <div className="flex justify-between text-muted-foreground">
                        <span>Models listed</span>
                        <span className="font-mono text-foreground">{probe.model_count}</span>
                      </div>
                    )}
                    {probe?.voice_count !== undefined && (
                      <div className="flex justify-between text-muted-foreground">
                        <span>Voices accessible</span>
                        <span className="font-mono text-foreground">{probe.voice_count}</span>
                      </div>
                    )}
                    {Array.isArray(probe?.available_target_models) && (
                      <div className="pt-1 text-muted-foreground">
                        <span className="block">Target models available:</span>
                        <span className="font-mono text-foreground break-all">
                          {probe.available_target_models.length > 0
                            ? probe.available_target_models.join(", ")
                            : "none"}
                        </span>
                      </div>
                    )}
                    {probe?.retry_after && (
                      <div className="flex justify-between text-amber-400">
                        <span>Retry-After</span>
                        <span className="font-mono">{probe.retry_after}s</span>
                      </div>
                    )}
                    {probe?.note && (
                      <p className="text-[11px] text-muted-foreground break-words pt-1">{probe.note}</p>
                    )}
                  </div>
                ))}
            </CardContent>
          </Card>
        )}

        {/* Legacy 8 Core Readiness Cards (graceful fallback during backend rollout) */}
        {report && !hasStructuredProviders && (
          <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
            {/* 1. Sarvam AI */}
            <Card className="border-primary/40 bg-surface">
              <CardHeader className="pb-2">
                <div className="flex items-center justify-between gap-2">
                  <CardTitle className="text-sm flex items-center gap-1.5">
                    <Volume2 className="h-4 w-4 text-primary" />
                    Sarvam AI
                  </CardTitle>
                  <Badge variant="default" className="text-[10px]">Primary</Badge>
                </div>
                <CardDescription className="text-xs">Primary STT &amp; TTS (te / hi / en)</CardDescription>
              </CardHeader>
              <CardContent className="space-y-2 text-xs">
                <Badge
                  variant={circuitBadgeVariant(
                    report.credentials_present.sarvam_api_key || report.credentials_present.sarvam_tts_api_key,
                    report.tts_circuits.sarvam_tts,
                    report.probes?.sarvam_tts_minimal
                  )}
                >
                  {circuitStatusLabel(
                    report.credentials_present.sarvam_api_key || report.credentials_present.sarvam_tts_api_key,
                    report.tts_circuits.sarvam_tts,
                    report.probes?.sarvam_tts_minimal
                  )}
                </Badge>
                <div className="space-y-1 text-muted-foreground pt-1">
                  <div className="flex justify-between">
                    <span>STT Key</span>
                    <span className="font-mono text-foreground">{report.credentials_present.sarvam_api_key ? "set" : "missing"}</span>
                  </div>
                  <div className="flex justify-between">
                    <span>TTS Key</span>
                    <span className="font-mono text-foreground">
                      {report.credentials_present.sarvam_tts_api_key
                        ? "dedicated"
                        : report.credentials_present.sarvam_api_key
                        ? "shared"
                        : "missing"}
                    </span>
                  </div>
                  <div className="flex justify-between">
                    <span>Streaming Modes</span>
                    <span className="font-mono text-foreground">
                      {report.runtime.effective_stt_mode}/{report.runtime.effective_tts_mode}
                    </span>
                  </div>
                </div>
                <p className="text-[11px] text-muted-foreground border-t border-border/60 pt-2">
                  {report.probes?.sarvam_tts_minimal
                    ? report.probes.sarvam_tts_minimal.note ??
                      `2-char probe returned HTTP ${report.probes.sarvam_tts_minimal.http_status ?? "err"} in ${report.probes.sarvam_tts_minimal.elapsed_ms ?? "?"}ms.`
                    : "No public balance API. Check Sarvam Settings -> Billing or enable the opt-in 2-char check."}
                </p>
              </CardContent>
            </Card>

            {/* 2. Cartesia */}
            <Card>
              <CardHeader className="pb-2">
                <div className="flex items-center justify-between gap-2">
                  <CardTitle className="text-sm flex items-center gap-1.5">
                    <Volume2 className="h-4 w-4 text-muted-foreground" />
                    Cartesia
                  </CardTitle>
                  <Badge variant="outline" className="text-[10px]">Fallback</Badge>
                </div>
                <CardDescription className="text-xs">Secondary TTS fallback</CardDescription>
              </CardHeader>
              <CardContent className="space-y-2 text-xs">
                <Badge
                  variant={circuitBadgeVariant(
                    report.credentials_present.cartesia_api_key,
                    report.tts_circuits.cartesia_tts,
                    report.probes?.cartesia_voices
                  )}
                >
                  {circuitStatusLabel(
                    report.credentials_present.cartesia_api_key,
                    report.tts_circuits.cartesia_tts,
                    report.probes?.cartesia_voices
                  )}
                </Badge>
                <div className="space-y-1 text-muted-foreground pt-1">
                  <div className="flex justify-between">
                    <span>API Key</span>
                    <span className="font-mono text-foreground">{report.credentials_present.cartesia_api_key ? "set" : "missing"}</span>
                  </div>
                  {report.probes?.cartesia_voices?.voice_count !== undefined && (
                    <div className="flex justify-between">
                      <span>Voices Accessible</span>
                      <span className="font-mono text-foreground">{report.probes.cartesia_voices.voice_count}</span>
                    </div>
                  )}
                  {report.probes?.cartesia_voices?.elapsed_ms !== undefined && (
                    <div className="flex justify-between">
                      <span>Probe Latency</span>
                      <span className="font-mono text-foreground">{report.probes.cartesia_voices.elapsed_ms} ms</span>
                    </div>
                  )}
                </div>
              </CardContent>
            </Card>

            {/* 3. OpenAI */}
            <Card>
              <CardHeader className="pb-2">
                <div className="flex items-center justify-between gap-2">
                  <CardTitle className="text-sm flex items-center gap-1.5">
                    <Server className="h-4 w-4 text-muted-foreground" />
                    OpenAI
                  </CardTitle>
                  <Badge variant="outline" className="text-[10px]">LLM / Fallback</Badge>
                </div>
                <CardDescription className="text-xs">LLM, fallback STT &amp; TTS</CardDescription>
              </CardHeader>
              <CardContent className="space-y-2 text-xs">
                <Badge
                  variant={circuitBadgeVariant(
                    report.credentials_present.openai_api_key,
                    report.tts_circuits.openai_tts,
                    report.probes?.openai_models
                  )}
                >
                  {circuitStatusLabel(
                    report.credentials_present.openai_api_key,
                    report.tts_circuits.openai_tts,
                    report.probes?.openai_models
                  )}
                </Badge>
                <div className="space-y-1 text-muted-foreground pt-1">
                  <div className="flex justify-between">
                    <span>API Key</span>
                    <span className="font-mono text-foreground">{report.credentials_present.openai_api_key ? "set" : "missing"}</span>
                  </div>
                  {report.probes?.openai_models?.model_count !== undefined && (
                    <div className="flex justify-between">
                      <span>Models Listed</span>
                      <span className="font-mono text-foreground">{report.probes.openai_models.model_count}</span>
                    </div>
                  )}
                  {report.probes?.openai_models?.retry_after && (
                    <div className="flex justify-between text-amber-400">
                      <span>Retry-After</span>
                      <span className="font-mono">{report.probes.openai_models.retry_after}s</span>
                    </div>
                  )}
                  {report.probes?.openai_models?.http_status === 403 && (
                    <p className="text-[11px] text-amber-300 border-t border-border/60 pt-1.5">
                      403 indicates a restricted project key (missing <code className="font-mono">models.read</code> scope) or org/region block — distinct from invalid key 401.
                    </p>
                  )}
                </div>
              </CardContent>
            </Card>

            {/* 4. Groq */}
            <Card>
              <CardHeader className="pb-2">
                <div className="flex items-center justify-between gap-2">
                  <CardTitle className="text-sm flex items-center gap-1.5">
                    <Zap className="h-4 w-4 text-muted-foreground" />
                    Groq
                  </CardTitle>
                  <Badge variant="outline" className="text-[10px]">Fast LLM</Badge>
                </div>
                <CardDescription className="text-xs">Low-latency LLM &amp; STT inference</CardDescription>
              </CardHeader>
              <CardContent className="space-y-2 text-xs">
                <Badge
                  variant={circuitBadgeVariant(
                    report.credentials_present.groq_api_key,
                    undefined,
                    report.probes?.groq_models
                  )}
                >
                  {circuitStatusLabel(
                    report.credentials_present.groq_api_key,
                    undefined,
                    report.probes?.groq_models
                  )}
                </Badge>
                <div className="space-y-1 text-muted-foreground pt-1">
                  <div className="flex justify-between">
                    <span>API Key</span>
                    <span className="font-mono text-foreground">{report.credentials_present.groq_api_key ? "set" : "missing"}</span>
                  </div>
                  {report.probes?.groq_models?.model_count !== undefined && (
                    <div className="flex justify-between">
                      <span>Models Listed</span>
                      <span className="font-mono text-foreground">{report.probes.groq_models.model_count}</span>
                    </div>
                  )}
                  {Array.isArray(report.probes?.groq_models?.available_target_models) && (
                    <div className="flex justify-between gap-2">
                      <span className="shrink-0">Target Models</span>
                      <span className="font-mono text-foreground text-right break-all">
                        {report.probes.groq_models.available_target_models.join(", ") || "none"}
                      </span>
                    </div>
                  )}
                  {report.probes?.groq_models?.elapsed_ms !== undefined && (
                    <div className="flex justify-between">
                      <span>Probe Latency</span>
                      <span className="font-mono text-foreground">{report.probes.groq_models.elapsed_ms} ms</span>
                    </div>
                  )}
                </div>
              </CardContent>
            </Card>

            {/* 5. Twilio Voice */}
            <Card>
              <CardHeader className="pb-2">
                <div className="flex items-center justify-between gap-2">
                  <CardTitle className="text-sm flex items-center gap-1.5">
                    <PhoneCall className="h-4 w-4 text-muted-foreground" />
                    Twilio Voice
                  </CardTitle>
                  <Badge variant={report.runtime.enable_live_calls ? "success" : "warning"} className="text-[10px]">
                    {report.runtime.enable_live_calls ? "Live On" : "Live Off"}
                  </Badge>
                </div>
                <CardDescription className="text-xs">PSTN &amp; Media Stream WS</CardDescription>
              </CardHeader>
              <CardContent className="space-y-2 text-xs">
                {(() => {
                  const configured =
                    report.credentials_present.twilio_account_sid &&
                    report.credentials_present.twilio_auth_token &&
                    report.credentials_present.twilio_from_number;
                  const probe = report.probes?.twilio;
                  return (
                    <>
                      <Badge variant={!configured ? "danger" : probe ? (probe.ok ? "success" : "danger") : "secondary"}>
                        {!configured
                          ? "Incomplete Config"
                          : probe
                          ? probe.ok
                            ? `Active (${probe.account?.type ?? "Account"})`
                            : "API Error"
                          : "Configured (Not Probed)"}
                      </Badge>
                      <div className="space-y-1 text-muted-foreground pt-1">
                        <div className="flex justify-between">
                          <span>Balance</span>
                          <span className="font-mono text-foreground">
                            {probe?.balance?.balance !== undefined
                              ? `${probe.balance.balance} ${probe.balance.currency ?? ""}`
                              : "—"}
                          </span>
                        </div>
                        <div className="flex justify-between">
                          <span>From Number</span>
                          <span className="font-mono text-foreground">
                            {report.credentials_present.twilio_from_number_masked ?? "missing"}
                          </span>
                        </div>
                        <div className="flex justify-between">
                          <span>Authorized Test #s</span>
                          <span className="font-mono text-foreground">
                            {report.runtime.authorized_test_numbers_count}{" "}
                            {report.runtime.authorized_test_numbers_valid ? "valid" : "(invalid)"}
                          </span>
                        </div>
                        <div className="flex justify-between">
                          <span>&lt;Say&gt; Fallback</span>
                          <span className="font-mono text-foreground">
                            {report.runtime.twilio_say_fallback_enabled ? "enabled" : "off"}
                          </span>
                        </div>
                      </div>
                    </>
                  );
                })()}
              </CardContent>
            </Card>

            {/* 6. WhatsApp */}
            <Card>
              <CardHeader className="pb-2">
                <div className="flex items-center justify-between gap-2">
                  <CardTitle className="text-sm flex items-center gap-1.5">
                    <MessageSquare className="h-4 w-4 text-muted-foreground" />
                    WhatsApp
                  </CardTitle>
                  <Badge variant={report.whatsapp.is_twilio_sandbox ? "warning" : "outline"} className="text-[10px]">
                    {report.whatsapp.is_twilio_sandbox ? "Sandbox" : report.whatsapp.provider}
                  </Badge>
                </div>
                <CardDescription className="text-xs">Appointment confirmation alerts</CardDescription>
              </CardHeader>
              <CardContent className="space-y-2 text-xs">
                <Badge variant={report.whatsapp.ready ? "success" : "warning"}>
                  {report.whatsapp.ready ? "Config Ready" : `${report.whatsapp.blockers.length} Blocker(s)`}
                </Badge>
                <div className="space-y-1 text-muted-foreground pt-1">
                  <div className="flex justify-between">
                    <span>Sender</span>
                    <span className="font-mono text-foreground">{report.whatsapp.sender_masked ?? "missing"}</span>
                  </div>
                  <div className="flex justify-between">
                    <span>Appt Templates</span>
                    <span className="font-mono text-foreground">
                      {["en", "te", "hi"]
                        .map((l) => `${l}:${report.whatsapp.appointment_templates[l]?.valid_hx_format ? "ok" : "-"}`)
                        .join(" ")}
                    </span>
                  </div>
                  <div className="flex justify-between">
                    <span>Location Templates</span>
                    <span className="font-mono text-foreground">
                      {["en", "te", "hi"]
                        .map((l) => `${l}:${report.whatsapp.location_templates[l]?.valid_hx_format ? "ok" : "-"}`)
                        .join(" ")}
                    </span>
                  </div>
                  <div className="flex justify-between">
                    <span>Callback HTTPS</span>
                    <span className="font-mono text-foreground">
                      {report.whatsapp.callback_url.scheme === "https" ? "yes" : "no"}
                    </span>
                  </div>
                </div>
              </CardContent>
            </Card>

            {/* 7. PostgreSQL */}
            <Card>
              <CardHeader className="pb-2">
                <div className="flex items-center justify-between gap-2">
                  <CardTitle className="text-sm flex items-center gap-1.5">
                    <Database className="h-4 w-4 text-muted-foreground" />
                    PostgreSQL
                  </CardTitle>
                  <Badge variant="outline" className="text-[10px]">DB</Badge>
                </div>
                <CardDescription className="text-xs">Primary relational store &amp; RLS</CardDescription>
              </CardHeader>
              <CardContent className="space-y-2 text-xs">
                {(() => {
                  const db = report.infra?.database;
                  return (
                    <>
                      <Badge variant={!db ? "secondary" : db.ok ? "success" : "danger"}>
                        {!db ? "Not Probed" : db.ok ? "Healthy" : `Failed (${db.error_type ?? "err"})`}
                      </Badge>
                      <div className="space-y-1 text-muted-foreground pt-1">
                        <div className="flex justify-between">
                          <span>Latency</span>
                          <span className="font-mono text-foreground">
                            {db?.latency_ms !== undefined ? `${db.latency_ms} ms` : "—"}
                          </span>
                        </div>
                        <div className="flex justify-between">
                          <span>Pool Size</span>
                          <span className="font-mono text-foreground">
                            {db?.pool && typeof db.pool.pool_size === "number" ? db.pool.pool_size : "—"}
                          </span>
                        </div>
                        <div className="flex justify-between">
                          <span>Object Storage</span>
                          <span className="font-mono text-foreground">
                            {report.credentials_present.s3_endpoint_configured ? "configured" : "optional/off"}
                          </span>
                        </div>
                      </div>
                    </>
                  );
                })()}
              </CardContent>
            </Card>

            {/* 8. Redis */}
            <Card>
              <CardHeader className="pb-2">
                <div className="flex items-center justify-between gap-2">
                  <CardTitle className="text-sm flex items-center gap-1.5">
                    <Server className="h-4 w-4 text-muted-foreground" />
                    Redis
                  </CardTitle>
                  <Badge variant="outline" className="text-[10px]">Cache / State</Badge>
                </div>
                <CardDescription className="text-xs">Call state, audio &amp; job queue</CardDescription>
              </CardHeader>
              <CardContent className="space-y-2 text-xs">
                {(() => {
                  const redis = report.infra?.redis;
                  return (
                    <>
                      <Badge variant={!redis ? "secondary" : redis.ok ? "success" : "danger"}>
                        {!redis ? "Not Probed" : redis.ok ? "Healthy" : `Failed (${redis.error_type ?? "err"})`}
                      </Badge>
                      <div className="space-y-1 text-muted-foreground pt-1">
                        <div className="flex justify-between">
                          <span>PING Latency</span>
                          <span className="font-mono text-foreground">
                            {redis?.latency_ms !== undefined ? `${redis.latency_ms} ms` : "—"}
                          </span>
                        </div>
                        <div className="flex justify-between">
                          <span>Event Loop Lag</span>
                          <span className="font-mono text-foreground">
                            {report.runtime.event_loop_lag_ms.toFixed(1)} ms
                          </span>
                        </div>
                        <div className="flex justify-between">
                          <span>Peak Loop Lag</span>
                          <span className="font-mono text-foreground">
                            {report.runtime.event_loop_max_lag_ms.toFixed(0)} ms
                          </span>
                        </div>
                      </div>
                    </>
                  );
                })()}
              </CardContent>
            </Card>
          </div>
        )}

        {/* Actionable Issues & Recommended Fixes */}
        {report && (
          <Card>
            <CardHeader className="pb-3">
              <CardTitle className="text-base flex items-center gap-2">
                {criticalCount > 0 ? (
                  <XCircle className="h-4 w-4 text-rose-400 shrink-0" />
                ) : warningCount > 0 ? (
                  <AlertTriangle className="h-4 w-4 text-amber-400 shrink-0" />
                ) : (
                  <CheckCircle2 className="h-4 w-4 text-emerald-400 shrink-0" />
                )}
                Quota Errors, Missing Config &amp; Recommended Fixes
              </CardTitle>
              <CardDescription className="text-xs">
                Prioritized remediation steps derived from live probes, circuit cooldowns, and environment checks.
              </CardDescription>
            </CardHeader>
            <CardContent className="space-y-2.5">
              {recommendations.length === 0 ? (
                <p className="text-xs text-emerald-400">
                  No configuration blockers or quota errors reported in the latest snapshot.
                  {!report.probe_executed && " Click Run Diagnostics above to probe live APIs, DB, and Redis."}
                </p>
              ) : (
                recommendations.map((item, idx) => (
                  <div
                    key={`${item.provider}-${idx}`}
                    className={`rounded-lg border p-3 text-xs space-y-1 min-w-0 ${
                      item.severity === "critical"
                        ? "border-rose-500/30 bg-rose-500/5"
                        : item.severity === "warning"
                        ? "border-amber-500/30 bg-amber-500/5"
                        : "border-border/80 bg-surface-raised/40"
                    }`}
                  >
                    <div className="flex flex-wrap items-center gap-2">
                      <Badge
                        variant={
                          item.severity === "critical"
                            ? "danger"
                            : item.severity === "warning"
                            ? "warning"
                            : "secondary"
                        }
                        className="text-[10px] py-0"
                      >
                        {item.severity}
                      </Badge>
                      <span className="font-semibold text-foreground">{item.provider}</span>
                    </div>
                    <p className="text-foreground/90 break-words">{item.issue}</p>
                    <p className="text-muted-foreground break-words">Fix: {item.fix}</p>
                  </div>
                ))
              )}
            </CardContent>
          </Card>
        )}

        {/* Voice Readiness per Language */}
        {report && (
          <div className="grid gap-4 lg:grid-cols-3">
            {Object.entries(report.voice_readiness).map(([lang, info]) => (
              <Card key={lang}>
                <CardHeader className="pb-2">
                  <div className="flex items-center justify-between gap-2">
                    <CardTitle className="text-sm font-mono">{lang}</CardTitle>
                    <Badge variant={info.ready ? "secondary" : "danger"} className="text-[10px]">
                      {info.ready ? "Config passed" : "Config blocked"}
                    </Badge>
                  </div>
                </CardHeader>
                <CardContent className="space-y-2 text-xs text-muted-foreground">
                  <div>
                    <span className="text-foreground/80 font-medium">STT Routes: </span>
                    <span className="font-mono break-words">{info.stt_routes.join(" → ") || "none"}</span>
                  </div>
                  <div>
                    <span className="text-foreground/80 font-medium">LLM order </span>
                    <span className="font-mono break-words">{report.routing?.llm_order?.join(" → ") || "unreported"}</span>
                  </div>
                  <div>
                    <span className="text-foreground/80 font-medium">TTS Routes: </span>
                    <span className="font-mono break-words">{info.tts_routes.join(" → ") || "none"}</span>
                  </div>
                  {info.speech_blockers.length > 0 && (
                    <div className="text-rose-400 break-words">
                      Speech blockers: {info.speech_blockers.join("; ")}
                    </div>
                  )}
                  {info.call_blockers.length > 0 && (
                    <div className="text-rose-400 break-words">
                      Call blockers: {info.call_blockers.join("; ")}
                    </div>
                  )}
                  {info.warnings.length > 0 && (
                    <div className="text-amber-400 break-words">Warnings: {info.warnings.join("; ")}</div>
                  )}
                </CardContent>
              </Card>
            ))}
          </div>
        )}

        {/* Recent Twilio Activity (Redacted) */}
        {report?.probes?.twilio && (
          <div className="grid gap-4 lg:grid-cols-2">
            <Card className="min-w-0">
              <CardHeader className="pb-2">
                <CardTitle className="text-sm">Recent Twilio Calls (Last 5)</CardTitle>
                <CardDescription className="text-xs">Masked SIDs and last-4 digits only</CardDescription>
              </CardHeader>
              <CardContent className="space-y-2 text-xs">
                {(report.probes.twilio.recent_calls ?? []).length === 0 ? (
                  <p className="text-muted-foreground">No recent calls returned.</p>
                ) : (
                  <div className="overflow-x-auto">
                    <table className="w-full text-left border-collapse">
                      <thead>
                        <tr className="border-b border-border/60 text-muted-foreground">
                          <th className="py-1.5 pr-2 font-medium">SID</th>
                          <th className="py-1.5 pr-2 font-medium">To</th>
                          <th className="py-1.5 pr-2 font-medium">Status</th>
                          <th className="py-1.5 font-medium">Duration</th>
                        </tr>
                      </thead>
                      <tbody>
                        {(report.probes.twilio.recent_calls ?? []).map((c, idx) => (
                          <tr key={`${c.sid_masked}-${idx}`} className="border-b border-border/30 font-mono">
                            <td className="py-1.5 pr-2">{c.sid_masked ?? "—"}</td>
                            <td className="py-1.5 pr-2">{c.to_masked ?? "—"}</td>
                            <td className="py-1.5 pr-2">{c.status ?? "—"}</td>
                            <td className="py-1.5">{c.duration_s ? `${c.duration_s}s` : "—"}</td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                )}

                {(report.probes.twilio.recent_error_notifications ?? []).length > 0 && (
                  <div className="pt-2 border-t border-border/60 space-y-1">
                    <p className="font-semibold text-amber-400">Recent Twilio Error Notifications</p>
                    {(report.probes.twilio.recent_error_notifications ?? []).slice(0, 5).map((n, idx) => (
                      <div key={idx} className="text-[11px] text-muted-foreground break-words">
                        <span className="font-mono text-foreground">{n.error_code}</span>{" "}
                        ({n.call_sid_masked ?? "no-call"}):{" "}
                        {explainTwilioErrorCode(n.error_code) ?? "Check Twilio Debugger."}
                      </div>
                    ))}
                  </div>
                )}
              </CardContent>
            </Card>

            <Card className="min-w-0">
              <CardHeader className="pb-2">
                <CardTitle className="text-sm">Recent WhatsApp Messages (Redacted)</CardTitle>
                <CardDescription className="text-xs">
                  Delivery statuses and Twilio WhatsApp error codes
                </CardDescription>
              </CardHeader>
              <CardContent className="space-y-2 text-xs">
                {(wa63007Count > 0 || emptyContentTemplates) && (
                  <div className="rounded-lg border border-rose-500/35 bg-rose-500/5 p-2.5 text-[11px] space-y-1 text-rose-200 break-words">
                    <p className="font-semibold text-rose-300">
                      WhatsApp Sender / Template Remediation ({wa63007Count > 0 ? `error 63007 × ${wa63007Count}` : "content_templates: []"})
                    </p>
                    {wa63007Count > 0 && <p>{explainTwilioErrorCode("63007")}</p>}
                    {emptyContentTemplates && (
                      <p>
                        No approved Content Templates found (<code className="font-mono">content_templates: []</code>). Create and approve
                        WhatsApp Content Templates (<code className="font-mono">HX...</code>) in Twilio Messaging → Content Template Builder.
                      </p>
                    )}
                  </div>
                )}

                {waMessages.length === 0 ? (
                  <p className="text-muted-foreground">No recent WhatsApp messages in last 10 Twilio records.</p>
                ) : (
                  <div className="overflow-x-auto">
                    <table className="w-full text-left border-collapse">
                      <thead>
                        <tr className="border-b border-border/60 text-muted-foreground">
                          <th className="py-1.5 pr-2 font-medium">SID</th>
                          <th className="py-1.5 pr-2 font-medium">To</th>
                          <th className="py-1.5 pr-2 font-medium">Status</th>
                          <th className="py-1.5 font-medium">Error</th>
                        </tr>
                      </thead>
                      <tbody>
                        {waMessages.map((m, idx) => (
                          <tr key={`${m.sid_masked}-${idx}`} className="border-b border-border/30">
                            <td className="py-1.5 pr-2 font-mono whitespace-nowrap">{m.sid_masked ?? "—"}</td>
                            <td className="py-1.5 pr-2 font-mono whitespace-nowrap">{m.to_masked ?? "—"}</td>
                            <td className="py-1.5 pr-2 font-mono whitespace-nowrap">{m.status ?? "—"}</td>
                            <td className="py-1.5 break-words">
                              {m.error_code ? (
                                <span className="text-rose-400">
                                  {m.error_code}
                                  {explainTwilioErrorCode(m.error_code) ? ` — ${explainTwilioErrorCode(m.error_code)}` : ""}
                                </span>
                              ) : (
                                "—"
                              )}
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                )}

                {Array.isArray(contentTemplates) && (
                  <div className="pt-2 border-t border-border/60 space-y-1">
                    <p className="font-semibold text-foreground/90">
                      Twilio Content Templates ({contentTemplates.length})
                    </p>
                    {contentTemplates.length === 0 ? (
                      <p className="text-[11px] text-amber-400">
                        No approved Content Templates found in this Twilio account.
                      </p>
                    ) : (
                      <ul className="space-y-0.5 text-[11px] text-muted-foreground font-mono">
                        {contentTemplates.slice(0, 8).map((t, idx) => (
                          <li key={idx}>
                            {t.sid_masked} · {t.friendly_name} ({t.language ?? "?"})
                          </li>
                        ))}
                      </ul>
                    )}
                  </div>
                )}
              </CardContent>
            </Card>
          </div>
        )}

        {/* Free-Tier TTS Alternatives (Sarvam remains primary) */}
        {report && report.free_tier_tts_alternatives.length > 0 && (
          <Card>
            <CardHeader className="pb-2">
              <div className="flex flex-wrap items-center gap-2">
                <CardTitle className="text-sm">Fallback TTS Reference Options</CardTitle>
                <Badge variant="default" className="text-[10px]">Sarvam Remains Primary</Badge>
              </div>
              <CardDescription className="text-xs">
                Evaluated only as contingency options if Sarvam credits are exhausted. No paid services are enabled automatically.
              </CardDescription>
            </CardHeader>
            <CardContent className="overflow-x-auto text-xs">
              <table className="w-full text-left border-collapse">
                <thead>
                  <tr className="border-b border-border/60 text-muted-foreground">
                    <th className="py-1.5 pr-3 font-medium">Provider</th>
                    <th className="py-1.5 pr-3 font-medium">Quota / Cost</th>
                    <th className="py-1.5 font-medium">Languages / Voices</th>
                  </tr>
                </thead>
                <tbody>
                  {report.free_tier_tts_alternatives.map((alt) => (
                    <tr key={alt.provider} className="border-b border-border/30">
                      <td className="py-2 pr-3 font-medium text-foreground">{alt.provider}</td>
                      <td className="py-2 pr-3 text-muted-foreground">{alt.free_monthly ?? alt.cost ?? "—"}</td>
                      <td className="py-2 font-mono text-muted-foreground">
                        {alt.languages
                          ? alt.languages.join(", ")
                          : alt.voices
                          ? Object.entries(alt.voices)
                              .map(([k, v]) => `${k}: ${v}`)
                              .join(", ")
                          : "—"}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </CardContent>
          </Card>
        )}

        {/* Raw Redacted JSON */}
        {report && (
          <details className="rounded-xl border border-border/80 bg-surface overflow-hidden">
            <summary className="cursor-pointer px-5 py-3 text-xs font-semibold text-muted-foreground hover:text-foreground flex items-center gap-2">
              <ShieldCheck className="h-4 w-4 text-emerald-400 shrink-0" />
              View Raw Redacted JSON Report
            </summary>
            <pre className="p-5 pt-2 text-[11px] font-mono text-foreground/90 overflow-x-auto max-h-96 bg-black/40 border-t border-border/60">
              {JSON.stringify(report, null, 2)}
            </pre>
          </details>
        )}
      </main>
    </div>
  );
}
