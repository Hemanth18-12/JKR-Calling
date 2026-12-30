import type { LiveTestCallCreate, LiveTestCallStarted } from "@jkr/contracts";

import { type ApiFetchOptions, apiFetch } from "./client";

function qs(workspaceId: string) {
  return `?${new URLSearchParams({ workspace_id: workspaceId }).toString()}`;
}

export type TestDestination = {
  id: string;
  masked: string;
  state: "pending" | "verified" | "failed";
  expires_at: string | null;
};
type DestinationList = {
  items: TestDestination[];
  enabled: boolean;
  can_send: boolean;
  admin_list_invalid: boolean;
};
const destinations = "/live-call/destinations";

export const liveCallApi = {
  destinations: (workspaceId: string, opts?: ApiFetchOptions) =>
    apiFetch<DestinationList>(destinations + qs(workspaceId), opts),
  requestCode: (workspaceId: string, data: { phone: string } | { destination_id: string }) =>
    apiFetch<TestDestination>(destinations + qs(workspaceId), { method: "POST", body: { ...data, consent: true } }),
  verify: (workspaceId: string, id: string, code: string) =>
    apiFetch<TestDestination>(`${destinations}/${id}/verify${qs(workspaceId)}`, { method: "POST", body: { code } }),
  remove: (workspaceId: string, id: string) =>
    apiFetch<{removed: boolean}>(`${destinations}/${id}${qs(workspaceId)}`, { method: "DELETE" }),
  start: (workspaceId: string, data: LiveTestCallCreate, opts?: ApiFetchOptions) =>
    apiFetch<LiveTestCallStarted>(`/live-call${qs(workspaceId)}`, { ...opts, method: "POST", body: data }),
};
