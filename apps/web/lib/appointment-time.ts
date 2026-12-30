export function workspaceDate(date: Date, timeZone: string) {
  return new Intl.DateTimeFormat("sv-SE", { timeZone }).format(date);
}

export function appointmentInstant(date: string, clock: string, timeZone: string) {
  const wallTime = Date.parse(`${date}T${clock}:00Z`);
  if (!Number.isFinite(wallTime)) throw new Error("Enter a valid date and time.");
  const format = new Intl.DateTimeFormat("sv-SE", {
    timeZone, year: "numeric", month: "2-digit", day: "2-digit",
    hour: "2-digit", minute: "2-digit", second: "2-digit", hourCycle: "h23",
  });
  const localMillis = (instant: number) =>
    Date.parse(format.format(instant).replace(" ", "T") + "Z");
  // Check both offsets around clock changes before accepting a local time.
  const candidates = new Set<number>();
  for (const delta of [-86400000, 0, 86400000]) {
    const sample = wallTime + delta;
    const candidate = wallTime - (localMillis(sample) - sample);
    if (localMillis(candidate) === wallTime) candidates.add(candidate);
  }
  if (candidates.size !== 1) throw new Error("This local time is skipped or repeated. Choose another time.");
  return new Date([...candidates][0]!).toISOString();
}
