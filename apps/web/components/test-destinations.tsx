"use client";

import { ApiClientError, liveCallApi, type TestDestination } from "@jkr/sdk";
import { Button, Input, Label } from "@jkr/ui";
import { useQuery } from "@tanstack/react-query";
import { CheckCircle2, Plus, ShieldCheck, Trash2 } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { isValidTestPhone } from "@/lib/call-test-state";

type Props = {
  workspaceId: string;
  disabled: boolean;
  selected: string;
  manual: string;
  onChange: (id: string, phone: string) => void;
};

export function TestDestinations({ workspaceId, disabled, selected, manual, onChange }: Props) {
  const { data, isLoading, isError, refetch } = useQuery({
    queryKey: ["test-destinations", workspaceId],
    queryFn: ({ signal }) => liveCallApi.destinations(workspaceId, { signal }),
    retry: false,
  });
  const [adding, setAdding] = useState(false);
  const [phone, setPhone] = useState("+91 ");
  const [consent, setConsent] = useState(false);
  const [challenge, setChallenge] = useState("");
  const [code, setCode] = useState("");
  const [removing, setRemoving] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [now, setNow] = useState(Date.now);
  const lock = useRef(false);
  const items = data?.items ?? [];
  const pending = items.some(item => item.state === "pending");
  useEffect(() => {
    if (!pending) return;
    const timer = window.setInterval(() => setNow(Date.now()), 1000);
    return () => window.clearInterval(timer);
  }, [pending]);

  function reset() {
    setError("");
    setNotice("");
    setCode("");
    setRemoving("");
    setChallenge("");
    setAdding(false);
    setConsent(false);
    setPhone("+91 ");
  }

  async function act(work: () => Promise<void>) {
    if (lock.current || disabled) return;
    lock.current = true;
    setBusy(true);
    setError("");
    setNotice("");
    try {
      await work();
    } catch (err) {
      setError(err instanceof ApiClientError ? err.message : "Connection failed. Refresh before retrying.");
    } finally {
      await refetch();
      setNow(Date.now());
      setBusy(false);
      lock.current = false;
    }
  }

  function send(item?: TestDestination) {
    void act(async () => {
      const result = await liveCallApi.requestCode(workspaceId, item ? { destination_id: item.id } : { phone });
      reset();
      setChallenge(result.id);
      setNotice("Code requested. Check your text messages.");
    });
  }

  return (
    <fieldset disabled={busy || disabled} aria-busy={busy || isLoading} className="min-w-0 space-y-3">
      <legend className="sr-only">Test destinations</legend>
      <div className="flex flex-wrap items-center justify-between gap-2">
        <span className="flex items-center gap-2 text-sm font-semibold">
          <ShieldCheck className="h-4 w-4 text-muted-foreground" /> Test numbers
        </span>
        {data && (
          <Button type="button" disabled={!data.can_send} variant="outline" onClick={() => {
            reset();
            onChange("", "");
            setAdding(!adding);
          }}>
            {adding ? "Cancel" : <><Plus className="h-4 w-4" /> Add Test Number</>}
          </Button>
        )}
      </div>
      {isLoading && <p role="status" className="text-sm">Loading saved numbers…</p>}
      {isError && <div role="alert" className="text-sm">
        Saved numbers unavailable. <button type="button" className="underline" onClick={() => void refetch()}>Retry</button>
      </div>}
      {data?.admin_list_invalid && <p role="alert" className="text-sm text-danger">
        The administrator list contains an invalid entry. Ask your administrator to check the list for missing country codes or wildcards.
      </p>}
      {data && !data.can_send && <p className="text-sm text-muted-foreground">
        SMS verification is off. Ask your administrator to enable it or use an administrator-approved number.
      </p>}
      {adding && (
        <div className="space-y-3 rounded-xl border border-border bg-background p-4">
          <Label htmlFor="lab-new-number">International mobile number</Label>
          <Input autoFocus autoComplete="tel" id="lab-new-number" type="tel" maxLength={40}
            value={phone} onChange={e => { setPhone(e.target.value); setConsent(false); }} />
          <p className="text-xs text-muted-foreground">Replace +91 with your country code. Verified numbers are shared with this workspace’s testers.</p>
          <label className="flex items-start gap-2 text-sm">
            <input type="checkbox" className="mt-1 h-4 w-4 shrink-0" checked={consent} onChange={e => setConsent(e.target.checked)} />
            I have permission to receive a verification SMS and test calls on this number.
          </label>
          <Button type="button" className="w-full" loading={busy}
            disabled={!consent || !isValidTestPhone(phone.replace(/[ ()-]/g, ""))} onClick={() => send()}>
            Send verification code
          </Button>
        </div>
      )}
      {data?.can_send && !adding && !items.length && (
        <p className="text-sm text-muted-foreground">Add your first number to verify it once and reuse it for future tests.</p>
      )}
      {items.map(item => {
        const seconds = Math.max(0, Math.ceil((Date.parse(item.expires_at ?? "") - now) / 1000)) || 0;
        const verified = item.state === "verified";
        const waiting = item.state === "pending" && seconds > 0;
        const open = item.id === challenge;
        const resend = Math.max(0, seconds - 240);
        return (
          <div key={item.id} className={`space-y-2 rounded-xl border p-3 ${selected === item.id ? "border-primary bg-primary/5" : "border-border"}`}>
            <div className="flex flex-wrap items-center justify-between gap-2">
              <label className="flex min-w-0 items-center gap-3">
                <input type="radio" name="test-number" checked={selected === item.id}
                  disabled={!verified || !data?.enabled} onChange={() => { reset(); onChange(item.id, ""); }} />
                <span className="space-y-1">
                  <span className="block font-mono text-sm">{item.masked}</span>
                  <span className={`flex items-center gap-1 text-xs ${verified ? "text-emerald-600" : waiting ? "text-muted-foreground" : "text-danger"}`}>
                    {verified && <CheckCircle2 className="h-3.5 w-3.5" />}
                    {verified ? "Verified" : waiting ? "Pending" : "Verification Failed"}
                  </span>
                </span>
              </label>
              <Button type="button" variant="ghost" aria-label={`Remove ${item.masked}`} onClick={() => { reset(); setRemoving(item.id); }}>
                <Trash2 className="h-4 w-4" />
              </Button>
            </div>
            {removing === item.id ? (
              <div className="space-y-2 text-sm">
                <p>Remove this workspace number? Separate administrator approvals still apply.</p>
                <Button type="button" variant="destructive" onClick={() => void act(async () => {
                  await liveCallApi.remove(workspaceId, item.id);
                  if (selected === item.id) onChange("", "");
                  reset();
                  setNotice("Number removed.");
                })}>Remove number</Button>
                <Button type="button" variant="ghost" onClick={reset}>Cancel</Button>
              </div>
            ) : !verified && data?.can_send && (
              <div className="space-y-2">
                {waiting && !open && <Button type="button" variant="outline" onClick={() => { reset(); setChallenge(item.id); }}>Enter code</Button>}
                {waiting && open && <>
                  <Label htmlFor="lab-code">Six-digit code · {Math.floor(seconds / 60)}:{String(seconds % 60).padStart(2, "0")} left</Label>
                  <Input id="lab-code" autoFocus autoComplete="one-time-code" inputMode="numeric" maxLength={6}
                    className="font-mono tracking-widest" value={code} onChange={e => setCode(e.target.value.replace(/\D/g, ""))} />
                  <Button type="button" className="w-full" disabled={code.length !== 6} loading={busy} onClick={() => void act(async () => {
                    await liveCallApi.verify(workspaceId, item.id, code);
                    reset();
                    onChange(item.id, "");
                    setNotice("Verified and selected for your next test.");
                  })}>Verify number</Button>
                </>}
                <Button type="button" variant="link" disabled={resend > 0} onClick={() => send(item)}>
                  {resend > 0 ? `Resend in ${resend}s` : "Resend code"}
                </Button>
              </div>
            )}
          </div>
        );
      })}
      {notice && <p role="status" className="text-sm">{notice}</p>}
      {error && <p role="alert" className="text-sm text-danger">{error}</p>}
      {!adding && (
        <div className="space-y-1">
          <Label htmlFor="live-call-to">Administrator-approved number</Label>
          <Input id="live-call-to" type="tel" autoComplete="off" value={manual} maxLength={40}
            placeholder={selected ? "Enter to switch from saved number" : "+91 …"}
            onChange={e => { reset(); onChange("", e.target.value); }} />
        </div>
      )}
    </fieldset>
  );
}
