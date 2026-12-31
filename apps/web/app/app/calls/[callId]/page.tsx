import { ApiClientError, callsApi, toolsApi } from "@jkr/sdk";
import { notFound } from "next/navigation";

import { CallDetail } from "@/components/call-detail";
import { getActiveWorkspaceContext } from "@/lib/session";

export default async function CallDetailPage({ params }: { params: { callId: string } }) {
  const { workspace, cookieHeader } = await getActiveWorkspaceContext();
  if (!workspace) notFound();

  const [call, toolExecutions] = await Promise.all([
    callsApi.get(workspace.id, params.callId, { cookieHeader }).catch((err) => {
      if (err instanceof ApiClientError && (err.status === 404 || err.status === 422)) return null;
      throw err;
    }),
    toolsApi.listExecutionsForCall(workspace.id, params.callId, { cookieHeader }).catch(() => []),
  ]);
  if (!call) notFound();

  return (
    <div className="p-4 sm:p-6 lg:p-8">
      <CallDetail call={call} toolExecutions={toolExecutions} workspaceId={workspace.id} />
    </div>
  );
}
