const TERMINAL = new Set([
  "completed",
  "terminated",
  "failed",
  "no_answer",
  "busy",
  "abandoned",
  "canceled",
  "cancelled",
  "transferred",
]);
export function isTerminalCall(status: string) {
  return TERMINAL.has(status);
}
export function isValidTestPhone(value: string) {
  return /^\+[1-9]\d{7,14}$/.test(value.trim());
}

// Mirrors the seeded calls:takeover roles. The server authorizes every request.
export function mayStopCall(role: string, superAdmin = false) {
  return superAdmin || ["workspace_owner", "workspace_admin", "jkr_admin", "platform_super_admin", "sales_manager"].includes(role);
}
