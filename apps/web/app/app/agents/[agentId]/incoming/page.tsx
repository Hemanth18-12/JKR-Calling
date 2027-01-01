import { agentsApi } from "@jkr/sdk";
import { notFound } from "next/navigation";

import { IncomingSettings } from "@/components/incoming-settings";
import { getActiveWorkspaceContext } from "@/lib/session";

export default async function IncomingPage({
  params,
}: {
  params: { agentId: string };
}) {
  const { workspace, cookieHeader } = await getActiveWorkspaceContext();
  if (!workspace) notFound();
  const agents = await agentsApi.list(workspace.id, { cookieHeader });
  const current = agents.find((agent) => agent.id === params.agentId);
  if (!current) notFound();

  return (
    <IncomingSettings
      key={workspace.id + current.id}
      workspaceId={workspace.id}
      agentId={current.id}
      agents={agents
        .filter(
          (agent) =>
            agent.id === current.id ||
            (agent.status === "active" && agent.published_version_id),
        )
        .map(({ id, name, status, published_version_id }) => ({
          id,
          name,
          published: status === "active" && Boolean(published_version_id),
        }))}
    />
  );
}
