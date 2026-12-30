import { operationsApi } from "@jkr/sdk";
import { notFound } from "next/navigation";

import { AppointmentsList } from "@/components/appointments-list";
import { getActiveWorkspaceContext } from "@/lib/session";

export default async function AppointmentsPage() {
  const { workspace, cookieHeader } = await getActiveWorkspaceContext();
  if (!workspace) notFound();

  const appointments = await operationsApi.listAppointments(workspace.id, undefined, { cookieHeader });

  return (
    <div className="space-y-6 p-4 sm:p-8">
      <div>
        <h1 className="font-display text-3xl font-semibold tracking-tight sm:text-4xl">Appointments</h1>
        <p className="text-muted-foreground">Booked by agents during calls via the book_appointment tool.</p>
      </div>
      <AppointmentsList workspaceId={workspace.id} appointments={appointments} timeZone={workspace.timezone} />
    </div>
  );
}
