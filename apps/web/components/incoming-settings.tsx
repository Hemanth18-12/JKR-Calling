"use client";

import { ApiClientError, apiFetch } from "@jkr/sdk";
import {
  Button,
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
  Input,
} from "@jkr/ui";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Plus, X } from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useRef, useState, type FormEvent } from "react";

import {
  days,
  incomingPath,
  settingsPayload,
  validateSettings,
  type IncomingStatus,
  type IncomingSettings as Settings,
} from "@/lib/incoming";

type Props = {
  workspaceId: string;
  agentId: string;
  agents: { id: string; name: string; published: boolean }[];
};
const control =
  "mt-1 block min-h-11 w-full min-w-0 rounded-lg border border-border bg-background px-3 py-2 text-sm focus-visible:outline-primary";
const checkbox = "size-5 shrink-0 accent-primary";
const hint = "text-sm text-muted-foreground";

export function IncomingSettings({ workspaceId, agentId, agents }: Props) {
  const path = incomingPath(workspaceId, agentId);
  const router = useRouter();
  const client = useQueryClient();
  const { data, error, isLoading, refetch } = useQuery({
    queryKey: [path],
    queryFn: ({ signal }) => apiFetch<IncomingStatus>(path, { signal }),
    retry: false,
    refetchOnWindowFocus: false,
  });
  const [draft, setDraft] = useState<Settings>();
  const [message, setMessage] = useState("");
  const [failure, setFailure] = useState("");
  const [busy, setBusy] = useState(false);
  const lock = useRef(false);
  const published = agents.find((agent) => agent.id === agentId)?.published;

  if (isLoading) return <p role="status">Loading incoming call settings…</p>;
  if (error || !data)
    return (
      <div className="space-y-3">
        <p role="alert">
          {error instanceof ApiClientError && error.status === 403
            ? "Ask a workspace member with permission to publish agents to manage incoming calls."
            : "Could not load incoming call settings. Check your connection and try again."}
        </p>
        <Button variant="outline" onClick={() => void refetch()}>
          Try again
        </Button>
      </div>
    );
  const form = draft ?? data;
  function update(changes: Partial<Settings>) {
    setDraft({ ...form, ...changes });
    setFailure("");
    setMessage("");
  }
  function hours(index: number, windows: string[]) {
    update({ hours: { ...form.hours, [index]: windows } });
  }
  async function save(event: FormEvent) {
    event.preventDefault();
    if (lock.current) return;
    const body = settingsPayload(form);
    const invalid = validateSettings(body);
    if (invalid) return setFailure(invalid);
    lock.current = true;
    setBusy(true);
    setFailure("");
    try {
      const saved = await apiFetch<IncomingStatus>(path, {
        method: "PUT",
        body,
      });
      client.setQueryData([path], saved);
      setDraft(undefined);
      setMessage("Incoming call settings saved.");
    } catch (e) {
      setFailure(
        e instanceof ApiClientError && e.status < 500
          ? e.status === 403
            ? "Publish permission is required to save changes."
            : e.status === 422
              ? "Check public names, aliases and answering hours. Each name must contain letters and no more than 12 words."
              : e.message
          : "Could not confirm your changes. Check your connection and reload before retrying.",
      );
    } finally {
      lock.current = false;
      setBusy(false);
    }
  }

  return (
    <form onSubmit={save} className="max-w-3xl space-y-5">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h2 className="text-xl font-semibold">Incoming Calls</h2>
        <p className={hint}>
          Saved settings ·{" "}
          {!data.enabled
            ? "Off"
            : data.problems.length
              ? "Needs setup"
              : "Enabled"}
        </p>
      </div>
      {data.problems.length > 0 && (
        <ul
          className="list-disc space-y-1 rounded-lg border border-amber-500/40 bg-amber-500/5 py-3 pl-8 pr-3 text-sm"
          aria-label="Setup issues"
        >
          {data.problems.map((problem) => (
            <li key={problem}>{problem}</li>
          ))}
        </ul>
      )}
      <fieldset disabled={busy} className="min-w-0 space-y-5">
        <Card>
          <CardHeader>
            <CardTitle>Call routing</CardTitle>
            <CardDescription>
              Choose an agent to edit its own settings. Calls use its currently
              published version.
            </CardDescription>
          </CardHeader>
          <CardContent className="space-y-4 text-sm">
            <label className="block">
              Agent
              <select
                className={control}
                value={agentId}
                disabled={!!draft}
                onChange={(event) =>
                  router.push(
                    `/app/agents/${event.target.value}/incoming` as never,
                  )
                }
              >
                {agents.map((a) => (
                  <option key={a.id} value={a.id}>
                    {a.name}
                    {a.published ? "" : " (inactive or unpublished)"}
                  </option>
                ))}
              </select>
            </label>
            {!published && (
              <Link
                href={`/app/agents/${agentId}/versions` as never}
                className="block text-primary underline"
              >
                Publish an active agent before enabling calls
              </Link>
            )}
            <label className="flex items-center gap-3 font-semibold">
              <input
                className={checkbox}
                type="checkbox"
                checked={form.enabled}
                disabled={!published && !form.enabled}
                onChange={(e) => update({ enabled: e.target.checked })}
              />
              Enable public inbound calling
            </label>
            <p className={hint}>
              Business calls use available workspace calling time. Keep this off
              until you are ready to receive calls.
            </p>
            <label className="block">
              Phone route
              <select
                className={control}
                value={form.mode}
                onChange={(e) =>
                  update({ mode: e.target.value as Settings["mode"] })
                }
              >
                <option value="shared">Shared JKR number</option>
                <option value="dedicated">Dedicated number</option>
              </select>
            </label>
            <p className={hint}>
              {form.mode === "shared"
                ? "The receptionist matches callers to your public name and approved aliases. Only enter information you want callers to hear."
                : "An operator must assign a dedicated number and configure its route. Both the route hours and your answering hours apply."}
            </p>
            <label className="block">
              Public business name
              <Input
                required
                minLength={2}
                maxLength={100}
                className="mt-1"
                value={form.name}
                onChange={(e) => update({ name: e.target.value })}
              />
            </label>
            <label className="block">
              Approved aliases (optional)
              <textarea
                rows={3}
                className={control}
                value={form.aliases.join("\n")}
                onChange={(e) =>
                  update({ aliases: e.target.value.split("\n") })
                }
              />
              <span className={hint}>
                One name per line, up to 10. Include alternate spellings in
                Telugu, Hindi or English.
              </span>
            </label>
          </CardContent>
        </Card>
        <Card>
          <CardHeader>
            <CardTitle>Answering hours</CardTitle>
            <CardDescription>
              Workspace time zone · {data.timezone} ·{" "}
              <Link href="/app/settings" className="underline">
                Workspace settings
              </Link>
            </CardDescription>
            <p className={hint}>
              Choose up to four periods per day. An end time of midnight means
              the end of that day.
            </p>
          </CardHeader>
          <CardContent className="divide-y divide-border">
            {days.map((day, index) => {
              const windows = form.hours[index] ?? [];
              return (
                <div
                  key={day}
                  className="grid items-start gap-2 py-3 sm:grid-cols-[7rem_1fr]"
                >
                  <div className="pt-1 text-sm font-medium">{day}</div>
                  <div className="min-w-0 space-y-2">
                    {windows.map((range, i) => {
                      const [start, end] = range.split("-");
                      function change(value: string) {
                        hours(
                          index,
                          windows.map((old, j) => (i === j ? value : old)),
                        );
                      }
                      return (
                        <div
                          key={i}
                          className="flex flex-wrap items-center gap-1.5"
                        >
                          <input
                            className="[color-scheme:dark] min-h-10 min-w-0 flex-1 rounded-md border border-border bg-background px-1 text-sm"
                            aria-label={day + " opening " + (i + 1)}
                            type="time"
                            required
                            value={start}
                            onChange={(e) => change(e.target.value + "-" + end)}
                          />
                          <span className={hint}>to</span>
                          <input
                            className="[color-scheme:dark] min-h-10 min-w-0 flex-1 rounded-md border border-border bg-background px-1 text-sm"
                            aria-label={day + " closing " + (i + 1)}
                            type="time"
                            required
                            value={end === "24:00" ? "00:00" : end}
                            onChange={(e) =>
                              change(
                                start +
                                  "-" +
                                  (e.target.value === "00:00"
                                    ? "24:00"
                                    : e.target.value),
                              )
                            }
                          />
                          <Button
                            type="button"
                            variant="ghost"
                            size="icon"
                            aria-label={"Remove " + day + " period " + (i + 1)}
                            onClick={() =>
                              hours(
                                index,
                                windows.filter((_, j) => j !== i),
                              )
                            }
                          >
                            <X size={16} />
                          </Button>
                        </div>
                      );
                    })}
                    <div className="flex flex-wrap items-center gap-2">
                      {!windows.length && <span className={hint}>Closed</span>}
                      {windows.length < 4 && (
                        <Button
                          type="button"
                          size="sm"
                          variant="outline"
                          aria-label={"Add " + day + " hours"}
                          onClick={() =>
                            hours(index, [
                              ...windows,
                              windows.length ? "-" : "09:00-17:00",
                            ])
                          }
                        >
                          <Plus size={14} />
                          Add hours
                        </Button>
                      )}
                    </div>
                  </div>
                </div>
              );
            })}
          </CardContent>
        </Card>
        <Card>
          <CardHeader>
            <CardTitle>Call handling</CardTitle>
          </CardHeader>
          <CardContent className="space-y-4 text-sm">
            <div className="grid gap-4 sm:grid-cols-2">
              <label>
                Outside answering hours
                <select
                  className={control}
                  value={form.outside_hours}
                  onChange={(e) =>
                    update({
                      outside_hours: e.target
                        .value as Settings["outside_hours"],
                    })
                  }
                >
                  <option value="reject">Reject the call</option>
                  <option value="message">Play a closed message</option>
                </select>
              </label>
              <label>
                Maximum call length (seconds)
                <Input
                  required
                  className="mt-1 min-h-11"
                  type="number"
                  min={30}
                  max={3600}
                  value={form.max_seconds || ""}
                  onChange={(e) =>
                    update({ max_seconds: Number(e.target.value) })
                  }
                />
              </label>
            </div>
            <label className="flex items-center gap-3">
              <input
                className={checkbox}
                type="checkbox"
                checked={form.callback_allowed}
                onChange={(e) => update({ callback_allowed: e.target.checked })}
              />
              Allow callers to request a callback during answering hours
            </label>
          </CardContent>
        </Card>
        <div className="space-y-3">
          {failure && (
            <p role="alert" className="text-sm text-danger">
              {failure}
            </p>
          )}
          <p role="status" className={hint}>
            {draft ? "Unsaved changes" : message}
          </p>
          <div className="flex flex-wrap gap-2">
            <Button
              size="lg"
              type="submit"
              disabled={!draft || (form.enabled && !published)}
              loading={busy}
            >
              Save settings
            </Button>
            {draft && (
              <Button
                type="button"
                size="lg"
                variant="ghost"
                onClick={() => {
                  setDraft(undefined);
                  setFailure("");
                }}
              >
                Discard
              </Button>
            )}
          </div>
        </div>
      </fieldset>
    </form>
  );
}
