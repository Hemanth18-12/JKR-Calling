export type IncomingSettings = {
  enabled: boolean;
  mode: "shared" | "dedicated";
  name: string;
  aliases: string[];
  hours: Record<string, string[]>;
  max_seconds: number;
  outside_hours: "reject" | "message";
  callback_allowed: boolean;
};

export type IncomingStatus = IncomingSettings & {
  timezone: string;
  problems: string[];
};

export const days = [
  "Monday",
  "Tuesday",
  "Wednesday",
  "Thursday",
  "Friday",
  "Saturday",
  "Sunday",
];

export function incomingPath(workspaceId: string, agentId: string) {
  return `/live-call/incoming/${encodeURIComponent(agentId)}?workspace_id=${encodeURIComponent(workspaceId)}`;
}

// Keep computed server status and workspace identity out of all updates.
export function settingsPayload(form: IncomingSettings): IncomingSettings {
  return {
    enabled: form.enabled,
    mode: form.mode,
    name: form.name.trim(),
    aliases: form.aliases.map((alias) => alias.trim()).filter(Boolean),
    hours: Object.fromEntries(
      Object.entries(form.hours).filter(([, windows]) => windows.length),
    ),
    max_seconds: form.max_seconds,
    outside_hours: form.outside_hours,
    callback_allowed: form.callback_allowed,
  };
}

export function validateSettings(form: IncomingSettings) {
  if (form.name.length < 2 || form.name.length > 100)
    return "Enter a public name of 2–100 characters.";
  if (
    form.aliases.length > 10 ||
    form.aliases.some((alias) => alias.length < 2 || alias.length > 100)
  )
    return "Use up to 10 aliases, each 2–100 characters long.";
  const names = [form.name, ...form.aliases].map((name) => name.toLowerCase());
  if (new Set(names).size !== names.length)
    return "Use different names for the display name and each alias.";
  if (form.enabled && !Object.keys(form.hours).length)
    return "Add answering hours for at least one day.";
  for (const [day, windows] of Object.entries(form.hours)) {
    let previousEnd = "";
    for (const window of [...windows].sort()) {
      const [start, end] = window.split("-");
      if (!start || !end || start >= end || start < previousEnd)
        return `Check ${days[Number(day)]}. Choose complete hours that do not overlap. Split overnight hours across two days.`;
      previousEnd = end;
    }
  }
}
