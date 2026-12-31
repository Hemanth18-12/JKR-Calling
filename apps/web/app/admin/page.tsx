import { adminCoinsApi } from "@jkr/sdk";
import { cookies } from "next/headers";
import { redirect } from "next/navigation";

import { AdminDashboard } from "@/components/admin-dashboard";
import { getServerSession } from "@/lib/session";

export const dynamic = "force-dynamic";

export default async function AdminPage() {
  const me = await getServerSession();

  if (!me) {
    redirect("/admin/login");
  }

  // Gate strictly on the server-issued platform super-admin flag rather than a hardcoded email.
  if (!me.user.is_platform_super_admin) {
    redirect("/admin/login?error=forbidden");
  }

  const cookieHeader = cookies().toString();

  const [overview, requests] = await Promise.all([
    adminCoinsApi.getOverview({ cookieHeader }).catch((err) => {
      console.error("[ADMIN OVERVIEW FETCH ERROR]", err);
      return null;
    }),
    adminCoinsApi.listTopupRequests(undefined, { cookieHeader }).catch((err) => {
      console.error("[ADMIN REQUESTS FETCH ERROR]", err);
      return null;
    }),
  ]);

  return (
    <AdminDashboard
      currentUser={me.user}
      initialOverview={overview}
      initialRequests={requests}
    />
  );
}
