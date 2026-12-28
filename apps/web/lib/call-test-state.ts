const TERMINAL = new Set([
  "completed",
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
