"use client";

import {
  LEAD_STAGES,
  LANGUAGE_OPTIONS,
  type ContactProfile,
  type ConsentEventOut,
  type AgentOut,
  type ContactOut,
} from "@jkr/contracts";
import { contactsApi, agentsApi } from "@jkr/sdk";
import { Button, Input, Textarea } from "@jkr/ui";
import { useRouter } from "next/navigation";
import Link from "next/link";
import { useEffect, useState, type FormEvent } from "react";

const select =
  "mt-1 block h-10 w-full min-w-0 rounded-lg border border-border bg-surface px-2";
const when = (date: string) => new Date(date).toLocaleString();
const words = (s: string) => s.replaceAll("_", " ");

export function ContactProfilePanel({
  workspaceId,
  contact,
}: {
  workspaceId: string;
  contact: ContactOut;
}) {
  const router = useRouter();
  const [data, setData] = useState<{
    profile: ContactProfile;
    consent: ConsentEventOut[];
    agents: AgentOut[];
  }>();
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [saved, setSaved] = useState(false);
  useEffect(() => {
    let current = true;
    Promise.all([
      contactsApi.profile(workspaceId, contact.id),
      contactsApi.listConsent(workspaceId, contact.id),
      agentsApi.list(workspaceId).catch(() => []),
    ])
      .then(([profile, consent, agents]) => {
        if (current) setData({ profile, consent, agents });
      })
      .catch(() => {
        if (current)
          setError("Could not load profile. Close and reopen to retry.");
      });
    return () => {
      current = false;
    };
  }, [workspaceId, contact.id, contact.consent_status]);

  if (!data)
    return error ? (
      <p role="alert">{error}</p>
    ) : (
      <p role="status">Loading profile…</p>
    );
  const { profile, consent, agents } = data;
  const save = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (busy || !profile.can_edit) return;
    const form = new FormData(event.currentTarget);
    const get = (name: string) => String(form.get(name) ?? "").trim();
    setBusy(true);
    setError("");
    try {
      await contactsApi.editProfile(workspaceId, contact.id, {
        notes: get("notes"),
        interests: get("interests"),
        assigned_agent_id: get("agent") || null,
        preferred_language: get("language") || null,
        conversion_status: get("stage") || null,
      });
      setSaved(true);
      router.refresh();
    } catch {
      setError("Could not save profile. Review your changes and try again.");
    } finally {
      setBusy(false);
    }
  };
  const oldStage =
    contact.conversion_status &&
    !LEAD_STAGES.some((s) => s === contact.conversion_status);
  const next = [
    profile.next_callback_at,
    ...(profile.history ?? [])
      .filter((i) =>
        ["scheduled", "pending", "confirmed", "queued"].includes(i.status),
      )
      .map((i) => i.scheduled_for),
  ]
    .filter((s): s is string => !!s && Date.parse(s) > Date.now())
    .sort((a, b) => Date.parse(a) - Date.parse(b))[0];
  return (
    <section
      aria-label={`Profile for ${contact.full_name}`}
      className="mt-3 space-y-4 rounded-xl border border-border p-3 text-sm"
    >
      <p className="break-words">
        {contact.email || "No email"} · {contact.location || "No location"}
      </p>
      <p>
        Last call ·{" "}
        {contact.last_call_at ? when(contact.last_call_at) : "No date recorded"}
      </p>
      {next && <p>Upcoming activity · {when(next)}</p>}
      <form onSubmit={save} onChange={() => setSaved(false)}>
        <fieldset
          disabled={busy || !profile.can_edit}
          className="min-w-0 space-y-3"
        >
          <div className="grid gap-3 sm:grid-cols-2">
            <label className="min-w-0">
              Lead stage
              <select
                name="stage"
                className={select}
                defaultValue={
                  oldStage ? "" : contact.conversion_status || "new"
                }
              >
                {oldStage && (
                  <option value="">{contact.conversion_status}</option>
                )}
                {LEAD_STAGES.map((s) => (
                  <option key={s} value={s}>
                    {words(s)}
                  </option>
                ))}
              </select>
            </label>
            <label className="min-w-0">
              Language
              <select
                name="language"
                defaultValue={contact.preferred_language || ""}
                className={select}
              >
                <option value="">No preference</option>
                {LANGUAGE_OPTIONS.map((o) => (
                  <option key={o.value} value={o.value}>
                    {o.label}
                  </option>
                ))}
              </select>
            </label>
            <label className="min-w-0">
              Assigned agent
              <select
                name="agent"
                defaultValue={profile.assigned_agent_id ?? ""}
                className={select}
              >
                <option value="">Unassigned</option>
                {profile.assigned_agent_id &&
                  !agents.some((a) => a.id === profile.assigned_agent_id) && (
                    <option value={profile.assigned_agent_id}>
                      Current assignment
                    </option>
                  )}
                {agents.map((a) => (
                  <option key={a.id} value={a.id}>
                    {a.name}
                  </option>
                ))}
              </select>
            </label>
            <label className="min-w-0">
              Interests
              <Input
                className="mt-1"
                name="interests"
                defaultValue={profile.interests}
                maxLength={500}
              />
            </label>
          </div>
          <label className="block">
            Team notes
            <Textarea
              name="notes"
              defaultValue={profile.notes}
              maxLength={1000}
              placeholder="Leave out personal health, payment and other sensitive details."
            />
          </label>
          <p className="text-xs text-muted-foreground">
            Labels are for tracking only. Changes here cannot schedule calls,
            confirm bookings or change consent.
          </p>
          {profile.can_edit && (
            <Button size="sm" type="submit" loading={busy}>
              Save profile
            </Button>
          )}
        </fieldset>
        {saved && <p role="status">Profile saved</p>}
        {error && <p role="alert">{error}</p>}
      </form>
      <h3 className="font-semibold">Consent history</h3>
      {!consent.length && <p>No consent events recorded.</p>}
      {consent.map((c) => (
        <p key={c.id}>
          {words(c.purpose)} · {words(c.source)} · {when(c.granted_at)}
          {c.revoked_at
            ? ` · revoked ${when(c.revoked_at)}`
            : c.expires_at
              ? ` · expiry ${when(c.expires_at)}`
              : ""}
        </p>
      ))}
      <h3 className="font-semibold">Recent activity</h3>
      {!profile.history ? (
        <p>Call viewing access is required.</p>
      ) : profile.history.length ? (
        <ul className="max-h-72 space-y-3 overflow-auto">
          {profile.history.map((item) => (
            <li key={item.kind + item.id}>
              {item.kind === "call" ? (
                <Link
                  className="underline text-primary"
                  href={`/app/calls/${item.id}` as never}
                >
                  Call details
                </Link>
              ) : (
                words(item.kind)
              )}
              {item.is_mock && " (mock)"} ·{" "}
              {item.channel && words(item.channel) + " · "}
              {words(item.status)}
              <p className="text-xs text-muted-foreground">
                {when(item.created_at)}
                {item.scheduled_for &&
                  ` · scheduled for ${when(item.scheduled_for)}`}
              </p>
            </li>
          ))}
        </ul>
      ) : (
        <p>No calls, appointments, messages or follow-ups recorded.</p>
      )}
    </section>
  );
}
