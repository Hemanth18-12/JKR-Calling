import { analyticsApi } from "@jkr/sdk";
import { notFound } from "next/navigation";

import { AnalyticsDashboard } from "@/components/analytics-dashboard";
import { getActiveWorkspaceContext } from "@/lib/session";

export default async function AnalyticsPage() {
  const { workspace, cookieHeader } = await getActiveWorkspaceContext();
  if (!workspace) notFound();

  const [overview, calls, quality, providers] = await Promise.all([
    analyticsApi.overview(workspace.id, { cookieHeader }).catch(() => null),
    analyticsApi.calls(workspace.id, { cookieHeader }).catch(() => null),
    analyticsApi.conversationQuality(workspace.id, { cookieHeader }).catch(() => null),
    analyticsApi.providers(workspace.id, { cookieHeader }).catch(() => null),
  ]);

  return (
    <div className="space-y-6 p-4 sm:p-8">
      <div>
        <h1 className="text-2xl font-semibold tracking-tight">Analytics</h1>
        <p className="text-muted-foreground">Based on saved calls, outcomes and quality evaluations.</p>
      </div>
      {overview && calls && quality && providers ? (
        <AnalyticsDashboard overview={overview} calls={calls} quality={quality} providers={providers} />
      ) : <p role="alert">Analytics could not be loaded. Check your workspace access and refresh this page.</p>}
    </div>
  );
}
