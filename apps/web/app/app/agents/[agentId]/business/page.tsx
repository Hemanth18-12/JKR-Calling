import { agentsApi, coinsApi } from "@jkr/sdk";
import { EmptyState } from "@jkr/ui";
import { notFound } from "next/navigation";

import { BusinessEditor } from "@/components/business-editor";
import { getActiveWorkspaceContext } from "@/lib/session";

export default async function AgentBusinessPage({
  params,
  searchParams,
}: {
  params: { agentId: string };
  searchParams: { version?: string };
}) {
  const { workspace, cookieHeader } = await getActiveWorkspaceContext();
  if (!workspace) notFound();

  const agent = await agentsApi.get(workspace.id, params.agentId, {
    cookieHeader,
  });
  const versionId = searchParams.version ?? agent.versions[0]?.id;
  if (!versionId) {
    return (
      <EmptyState
        title="No version yet"
        description="This agent has no versions."
      />
    );
  }

  const [version, wallet] = await Promise.all([
    agentsApi.getVersion(workspace.id, agent.id, versionId, { cookieHeader }),
    coinsApi.getWallet(workspace.id, { cookieHeader }).catch(() => null),
  ]);

  return (
    <BusinessEditor
      workspaceId={workspace.id}
      workspaceTimezone={workspace.timezone}
      wallet={wallet}
      key={version.id}
      agent={agent}
      version={version}
    />
  );
}
