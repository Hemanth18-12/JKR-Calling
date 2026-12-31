import { ApiClientError, liveCallApi } from "@jkr/sdk";
import { cookies } from "next/headers";
import { redirect } from "next/navigation";

import { AdminProviderDiagnostics } from "@/components/admin-provider-diagnostics";
import { getServerSession } from "@/lib/session";

export const dynamic = "force-dynamic";

export default async function AdminDiagnosticsPage() {
  const me = await getServerSession();

  if (!me) {
    redirect("/admin/login");
  }

  // Gate strictly on the server-issued platform super-admin flag.
  if (!me.user.is_platform_super_admin) {
    redirect("/admin/login?error=forbidden");
  }

  const cookieHeader = cookies().toString();
  let initialReport = null;
  let initialError: string | null = null;
  let initialErrorStatus: number | null = null;

  try {
    // Load only the non-billable config snapshot server-side; live probes run on explicit button click.
    initialReport = await liveCallApi.adminProviderDiagnostics({ probe: false, cookieHeader });
  } catch (err: unknown) {
    if (err instanceof ApiClientError) {
      initialErrorStatus = err.status;
      initialError = err.message;
    } else {
      initialError = err instanceof Error ? err.message : "Failed to load diagnostics snapshot.";
    }
  }

  return (
    <AdminProviderDiagnostics
      currentUser={me.user}
      initialReport={initialReport}
      initialError={initialError}
      initialErrorStatus={initialErrorStatus}
    />
  );
}
