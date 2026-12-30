import { integrationsApi } from "@jkr/sdk";
import { redirect } from "next/navigation";

import { IntegrationsPage } from "@/components/integrations-page";
import { getActiveWorkspaceContext } from "@/lib/session";

export default async function IntegrationsRoutePage() {
  const { workspace, cookieHeader } = await getActiveWorkspaceContext();
  if (!workspace) redirect("/app/dashboard");

  const [catalog, webhooks] = await Promise.all([
    integrationsApi.catalog(workspace.id, { cookieHeader }),
    integrationsApi.listWebhooks(workspace.id, { cookieHeader }),
  ]);

  return (
    <div className="space-y-6 p-4 sm:p-8">
      <div>
        <h1 className="font-display text-3xl font-semibold tracking-tight sm:text-4xl">Integrations</h1>
        <p className="text-muted-foreground">Set up outgoing webhooks and explore available connections.</p>
      </div>
      <IntegrationsPage workspaceId={workspace.id} catalog={catalog} webhooks={webhooks} />
    </div>
  );
}
