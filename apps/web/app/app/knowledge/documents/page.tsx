import { agentsApi, knowledgeApi } from "@jkr/sdk";
import { notFound } from "next/navigation";

import { KnowledgeDocuments } from "@/components/knowledge-documents";
import { getActiveWorkspaceContext } from "@/lib/session";

export default async function KnowledgeDocumentsPage() {
  const { workspace, cookieHeader } = await getActiveWorkspaceContext();
  if (!workspace) notFound();

  const [documents, agents] = await Promise.all([
    knowledgeApi.listDocuments(workspace.id, undefined, { cookieHeader }),
    agentsApi.list(workspace.id, { cookieHeader }),
  ]);

  return (
    <div className="space-y-6 p-4 sm:p-8">
      <div>
        <h1 className="font-display text-3xl font-semibold tracking-tight sm:text-4xl">Knowledge</h1>
        <p className="text-sm text-muted-foreground">
          Content agents can draw from during calls. Everything needs review before it&apos;s used in a live conversation.
        </p>
      </div>
      <KnowledgeDocuments
        workspaceId={workspace.id}
        documents={documents}
        agents={agents}
      />
    </div>
  );
}
