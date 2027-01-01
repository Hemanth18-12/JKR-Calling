import { agentsApi, analyticsApi, callsApi, campaignsApi, knowledgeApi, workspacesApi } from "@jkr/sdk";
import { CALL_STATUS_VARIANT } from "@jkr/contracts";
import { Badge, buttonVariants, Card, CardContent, CardDescription, CardHeader, CardTitle, EmptyState } from "@jkr/ui";
import { AlertCircle, ArrowRight, Bot, Calendar, CheckCircle2, Coins, Handshake, Megaphone, Phone, PhoneCall, Plus, Users } from "lucide-react";
import Link from "next/link";
import { cookies } from "next/headers";

import { CreateWorkspaceForm } from "@/components/create-workspace-form";
import { getServerSession } from "@/lib/session";
import { StartTourButton } from "@/components/guided-tour";
import { DashboardLiveTicker } from "@/components/dashboard/dashboard-live-ticker";
import { SetupChecklist } from "@/components/dashboard/dashboard-checklist";

const number = (value: number | null | undefined) => value == null ? "—" : value.toLocaleString("en-IN");

export default async function DashboardPage() {
  const me = await getServerSession();
  const cookieHeader = cookies().toString();
  const workspaces = await workspacesApi.list({ cookieHeader }).catch(() => null);
  if (!me) return null;

  if (!workspaces) {
    return <div className="mx-auto max-w-3xl p-6"><EmptyState icon={AlertCircle} title="Workspace unavailable" description="We could not load your workspaces. Refresh the page to try again." /></div>;
  }
  if (!workspaces.length) {
    return <div className="flex min-h-[70vh] items-center justify-center p-4 sm:p-8"><CreateWorkspaceForm /></div>;
  }

  const active = workspaces.find((w) => w.id === me.active_workspace_id) ?? workspaces[0];
  if (!active) return <div className="p-4"><CreateWorkspaceForm /></div>;
  const [overview, calls, agents, campaigns, docs] = await Promise.all([
    analyticsApi.overview(active.id, { cookieHeader }).catch(() => null),
    callsApi.list(active.id, undefined, { cookieHeader }).catch(() => null),
    agentsApi.list(active.id, { cookieHeader }).catch(() => null),
    campaignsApi.list(active.id, { cookieHeader }).catch(() => null),
    knowledgeApi.listDocuments(active.id, { cookieHeader }).catch(() => null),
  ]);

  const readyAgent = agents?.find((agent) => agent.status === "active" && agent.published_version_id);
  const recentCalls = calls?.slice(0, 6) ?? [];
  const metrics = [
    { label: "Total calls", value: number(overview?.total_calls), detail: overview ? `${number(overview.connected_calls)} connected` : "Data unavailable", icon: Phone },
    { label: "Connection rate", value: overview && overview.total_calls > 0 ? `${Math.round(overview.connect_rate * 100)}%` : "—", detail: overview ? (overview.total_calls ? "Connected calls" : "No calls recorded") : "Data unavailable", icon: PhoneCall },
    { label: "Appointments", value: number(overview?.appointments_booked), detail: overview ? "Bookings recorded" : "Data unavailable", icon: Calendar },
    { label: "Contacts reached", value: number(overview?.contacts_reached), detail: overview ? "Contacts on completed sessions" : "Data unavailable", icon: Users },
  ];
  const operations = [
    { label: "Active campaigns", value: number(overview?.active_campaigns), href: "/app/campaigns", icon: Megaphone },
    { label: "Pending handoffs", value: number(overview?.pending_handoffs), href: "/app/handoffs", icon: Handshake },
    { label: "Revenue events", value: number(overview?.revenue_event_count), href: "/app/analytics", icon: CheckCircle2 },
    { label: "Recorded pipeline value", value: overview ? `₹${(overview.revenue_paise / 100).toLocaleString("en-IN", { maximumFractionDigits: 2 })}` : "—", href: "/app/analytics", icon: Coins },
  ];

  return (
    <div className="mx-auto max-w-[1440px] space-y-6 p-4 sm:p-6 lg:p-8">
      <section className="flex flex-col gap-4 sm:flex-row sm:items-end sm:justify-between">
        <div className="min-w-0">
          <p className="mb-1.5 text-sm font-medium text-muted-foreground">{active.name}</p>
          <h1 className="font-display text-3xl font-bold tracking-tight text-foreground sm:text-4xl">Overview</h1>
          <p className="mt-1.5 text-sm text-muted-foreground">Welcome back, {me.user.full_name}.</p>
        </div>
        <div className="flex flex-wrap gap-2">
          <StartTourButton pageId="dashboard" label="Guide" variant="outline" size="sm" className="lg:hidden" />
          <Link href="/app/campaigns/new" className={buttonVariants({ size: "sm", variant: "outline" })}><Megaphone className="mr-1.5 h-4 w-4" /> New campaign</Link>
          <Link href="/app/agents/new" className={buttonVariants({ size: "sm", variant: "default" })}><Plus className="mr-1.5 h-4 w-4" /> Create agent</Link>
        </div>
      </section>

      <section aria-label="Workspace metrics" className="space-y-3">
        <div className="flex flex-wrap items-center justify-between gap-1">
          <h2 className="font-display text-lg font-semibold">Workspace metrics</h2>
          <p className="text-xs text-muted-foreground">All recorded activity, including test sessions</p>
        </div>
        <div id="tour-kpi-cards" className="grid grid-cols-2 overflow-hidden rounded-2xl border border-border bg-surface lg:grid-cols-4">
        {metrics.map(({ label, value, detail, icon: Icon }) => (
          <Card key={label} className="rounded-none border-0 border-border bg-transparent shadow-none odd:border-r max-lg:[&:nth-child(-n+2)]:border-b lg:[&:not(:last-child)]:border-r">
            <CardContent className="p-4 sm:p-6">
              <div className="mb-4 flex items-center justify-between gap-2">
                <p className="text-xs font-semibold leading-snug text-muted-foreground sm:text-sm">{label}</p>
                <span className="shrink-0 text-primary"><Icon className="h-4 w-4" /></span>
              </div>
              <p className="font-display text-2xl font-bold tabular-nums tracking-tight sm:text-3xl">{value}</p>
              <p className="mt-1.5 text-xs leading-snug text-muted-foreground">{detail}</p>
            </CardContent>
          </Card>
        ))}
        </div>
      </section>

      {agents && docs && calls && campaigns && <SetupChecklist agentId={readyAgent?.id} hasAgents={agents.length > 0} hasKnowledge={docs.length > 0} hasCalls={calls.length > 0} hasCampaigns={campaigns.length > 0} />}

      <section className="grid gap-4 lg:grid-cols-[minmax(0,1.5fr)_minmax(0,1fr)]">
        <Card className="min-w-0 overflow-hidden rounded-2xl border-border bg-surface shadow-none">
          <CardHeader className="p-6">
            <div className="flex items-center justify-between gap-3">
              <div>
                <CardTitle className="text-xl font-bold tracking-tight">Test your voice agent</CardTitle>
                <CardDescription className="mt-1">Try a text simulation before making a phone call.</CardDescription>
              </div>
              <span className="flex h-11 w-11 shrink-0 items-center justify-center rounded-2xl bg-primary/10 text-primary"><PhoneCall className="h-5 w-5" /></span>
            </div>
          </CardHeader>
          <CardContent className="space-y-3 px-6 pb-6 pt-0">
            <div className="flex items-center gap-3 rounded-xl border border-border bg-surface-raised/60 p-3">
              <span className="flex h-9 w-9 shrink-0 items-center justify-center rounded-xl bg-surface text-primary"><Bot className="h-5 w-5" /></span>
              <div className="min-w-0 flex-1">
                <p className="truncate text-sm font-semibold">{readyAgent?.name ?? (agents === null ? "Agent list unavailable" : "Choose an agent")}</p>
                <p className="text-xs leading-snug text-muted-foreground">{readyAgent ? "Ready for Test Lab" : "Create or publish an agent before a real phone test"}</p>
              </div>
              {readyAgent && <Badge variant="success">Published</Badge>}
            </div>
            <div className="grid gap-2 sm:grid-cols-2">
              <Link href={readyAgent ? `/app/agents/${readyAgent.id}/test#live-phone-test` : "/app/agents"} className={buttonVariants({ variant: "default" })}>
                {readyAgent ? "Phone test" : "Manage agents"} <ArrowRight className="ml-1 h-4 w-4" />
              </Link>
              <Link href={readyAgent ? `/app/agents/${readyAgent.id}/test#text-simulation` : "/app/agents"} className={buttonVariants({ variant: "outline" })}>Text simulation</Link>
            </div>
          </CardContent>
        </Card>
        <Card className="rounded-2xl border-border bg-surface shadow-none">
          <CardHeader className="p-6 pb-2">
            <CardTitle className="text-lg font-semibold">Workspace activity</CardTitle>
            <CardDescription>Manage ongoing operations.</CardDescription>
          </CardHeader>
          <CardContent id="tour-roi-ticker" className="grid grid-cols-2 gap-2 px-6 pb-6 pt-1">
            {operations.map(({ label, value, href, icon: Icon }) => (
              <Link key={label} href={href as never} className="rounded-xl border border-border bg-surface-raised/50 p-3 transition-colors hover:border-primary/40">
                <Icon className="mb-2 h-4 w-4 text-muted-foreground" />
                <p className="text-lg font-semibold tabular-nums">{value}</p>
                <p className="text-xs text-muted-foreground">{label}</p>
              </Link>
            ))}
          </CardContent>
        </Card>
      </section>

      <DashboardLiveTicker />

      <Card id="tour-recent-calls" className="overflow-hidden rounded-2xl border-border bg-surface shadow-none">
        <CardHeader className="flex flex-row items-center justify-between gap-3 border-b border-border p-6">
          <div className="min-w-0">
            <CardTitle className="text-lg">Recent calls</CardTitle>
            <CardDescription className="mt-1">View call status, outcomes and available recordings.</CardDescription>
          </div>
          <Link href="/app/calls" className="flex shrink-0 items-center gap-1 text-xs font-semibold text-primary hover:underline">All calls <ArrowRight className="h-4 w-4" /></Link>
        </CardHeader>
        <CardContent className="p-0">
          {calls === null ? (
            <div className="p-6"><EmptyState icon={AlertCircle} title="Calls unavailable" description="Could not load recent calls. Refresh the page to try again." /></div>
          ) : recentCalls.length === 0 ? (
            <div className="p-6"><EmptyState icon={Phone} title="No calls yet" description="Open your agent's Test Lab to run a conversation." action={<Link href="/app/agents" className={buttonVariants({ variant: "outline", size: "sm" })}>Open agents</Link>} /></div>
          ) : (
            <div className="divide-y divide-border">
              {recentCalls.map((call) => (
                <Link key={call.call_id} href={`/app/calls/${call.call_id}`} className="flex flex-wrap items-center gap-x-3 gap-y-2 px-4 py-3.5 transition-colors hover:bg-surface-raised sm:flex-nowrap sm:px-6">
                  <span className="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl border border-border bg-surface-raised text-muted-foreground">{call.campaign_id ? <Megaphone className="h-4 w-4" /> : <Phone className="h-4 w-4" />}</span>
                  <div className="min-w-0 flex-1">
                    <p className="truncate text-sm font-semibold">{call.contact_name ?? (call.is_mock ? "Text simulation" : "Phone call")}</p>
                    <p className="mt-0.5 flex flex-wrap gap-1.5 text-xs text-muted-foreground">
                      <span>{call.started_at ? new Date(call.started_at).toLocaleString("en-IN", { month: "short", day: "numeric", hour: "numeric", minute: "2-digit", timeZone: active.timezone }) : "Time unavailable"}</span>
                      {call.duration_seconds != null && <span>· {call.duration_seconds}s</span>}
                    </p>
                  </div>
                  <div className="ml-[3.25rem] flex flex-wrap items-center gap-2 sm:ml-0">
                    {call.is_mock && <Badge variant="mock">Simulation</Badge>}
                    {call.outcome_category && <Badge variant="outline" className="capitalize">{call.outcome_category.replace(/_/g, " ")}</Badge>}
                    <Badge variant={CALL_STATUS_VARIANT[call.status] ?? "secondary"} className="capitalize">{call.status.replace(/_/g, " ")}</Badge>
                    <ArrowRight className="hidden h-4 w-4 text-muted-foreground sm:block" />
                  </div>
                </Link>
              ))}
            </div>
          )}
        </CardContent>
      </Card>
    </div>
  );
}
