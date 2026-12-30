"use client";

import Link from "next/link";
import { useState } from "react";

export default function AccountDeletion() {
  const [confirmation, setConfirmation] = useState("");
  const [status, setStatus] = useState<"ready" | "busy" | "requested" | "login" | "error">("ready");

  async function submit() {
    setStatus("busy");
    try {
      const response = await fetch("/api/v1/auth/account-deletion", {
        method: "POST",
        credentials: "same-origin",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ confirmation }),
      });
      setStatus(response.status === 202 ? "requested" : response.status === 401 ? "login" : "error");
    } catch {
      setStatus("error");
    }
  }

  return (
    <main className="mx-auto max-w-xl space-y-5 px-6 py-12">
      <Link href="/" className="underline">JKR Calling</Link>
      <h1 className="text-3xl font-semibold">Request account deletion</h1>
      <p>Sign in to the account you want to delete. Your request goes to our team for review. You can still access your account while it is pending.</p>
      <p>We review your profile, sign-in information and workspace memberships. Shared business records and records required for legal or billing purposes may be retained.</p>
      {status === "requested" ? (
        <p role="status">Your request has been recorded. Account deletion is pending review.</p>
      ) : (
        <form className="space-y-4" onSubmit={(event) => { event.preventDefault(); void submit(); }}>
          <Link href="/login?redirect=%2Faccount-deletion" className="underline">Sign in or switch accounts</Link>
          <label className="block">
            Type DELETE to confirm your request
            <input className="mt-2 block w-full rounded border border-border bg-surface p-3"
              autoComplete="off" value={confirmation} onChange={(event) => setConfirmation(event.target.value)} />
          </label>
          <button className="rounded bg-primary px-4 py-3 text-primary-foreground disabled:opacity-50"
            disabled={confirmation !== "DELETE" || status === "busy"}>
            {status === "busy" ? "Submitting…" : "Request deletion"}
          </button>
          {status === "login" && <p role="alert">Sign in first, then submit your request.</p>}
          {status === "error" && <p role="alert">We could not verify submission. Check your connection and try again.</p>}
        </form>
      )}
    </main>
  );
}
