"use client";

import type { CallDetail, LiveTestCallStarted } from "@jkr/contracts";
import { ApiClientError, callsApi, coinsApi, liveCallApi } from "@jkr/sdk";
import {
  Badge,
  Button,
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
  Input,
  Label,
  useToast,
} from "@jkr/ui";
import { ExternalLink, PhoneCall } from "lucide-react";
import Link from "next/link";
import * as React from "react";

import { isTerminalCall, isValidTestPhone } from "@/lib/call-test-state";
import { EndCallButton } from "./end-call-button";
import { TestDestinations } from "./test-destinations";
import { inputStatusLabel, summarizeCall } from "@/lib/call-diagnostics";

export function LiveRealCallCard({
  workspaceId,
  agentId,
  canStop,
}: {
  canStop: boolean;
  workspaceId: string;
  agentId: string;
}) {
  const { toast } = useToast();
  const [customerName, setCustomerName] = React.useState("");
  const [toNumber, setToNumber] = React.useState("");
  const [destinationId, setDestinationId] = React.useState("");
  const dialNumber = toNumber.replace(/[ ()-]/g, "");
  const ready = Boolean(destinationId) || isValidTestPhone(dialNumber);
  const [authorized, setAuthorized] = React.useState(false);
  const [calling, setCalling] = React.useState(false);
  const [started, setStarted] = React.useState<LiveTestCallStarted | null>(
    null,
  );
  const [detail, setDetail] = React.useState<CallDetail | null>(null);
  const [stale, setStale] = React.useState(false);
  const [walletAttempt, setWalletAttempt] = React.useState(0);
  const [available, setAvailable] = React.useState<number | null>(null);
  const requestLock = React.useRef(false);
  const status = detail?.status ?? started?.status;
  const terminal = Boolean(status && isTerminalCall(status));
  const active = Boolean(started && !terminal);
  const evidence = detail ? summarizeCall(detail) : null;

  React.useEffect(() => {
    const controller = new AbortController();
    coinsApi.getWallet(workspaceId, { signal: controller.signal })
      .then(wallet => setAvailable(wallet.available_seconds))
      .catch(() => { if (!controller.signal.aborted) setAvailable(null); });
    if (started) window.dispatchEvent(new Event("jkr-wallet-changed"));
    return () => controller.abort();
  }, [workspaceId, started, terminal, walletAttempt]);

  React.useEffect(() => {
    if (!started) return;
    const controller = new AbortController();
    let timer: ReturnType<typeof setTimeout> | undefined;
    let disposed = false;
    const poll = async () => {
      let done = false;
      try {
        const result = await callsApi.get(workspaceId, started.call_id, {
          signal: controller.signal,
        });
        if (disposed) return;
        setDetail(result);
        setStale(false);
        done = isTerminalCall(result.status);
      } catch {
        if (!disposed) setStale(true);
      }
      if (!disposed && !done) timer = setTimeout(poll, 2500);
    };
    void poll();
    return () => {
      disposed = true;
      controller.abort();
      if (timer) clearTimeout(timer);
    };
  }, [started, workspaceId]);

  const call = async () => {
    if (
      requestLock.current ||
      active ||
      (available == null || available <= 0) ||
      !authorized ||
      !ready
    )
      return;
    requestLock.current = true;
    setCalling(true);
    setStarted(null);
    setDetail(null);
    setStale(false);
    try {
      const result = await liveCallApi.start(workspaceId, {
        agent_id: agentId,
        ...(destinationId ? { destination_id: destinationId } : { to_number: dialNumber }),
        customer_name: customerName.trim() || undefined,
      });
      setStarted(result);
      setAuthorized(false);
      toast({
        title: "Call requested",
        description:
          "Watch the provider status below. Dispatch does not mean the customer answered.",
        variant: "success",
      });
    } catch (err) {
      toast({
        title: "Could not place the call",
        description:
          err instanceof ApiClientError
            ? err.message
            : "Check the connection and try again.",
        variant: "danger",
      });
    } finally {
      setCalling(false);
      requestLock.current = false;
    }
  };

  return (
    <Card
      id="live-phone-test"
      className="scroll-mt-24 border-border/80 bg-surface shadow-sm"
    >
      <CardHeader>
        <CardTitle className="flex items-center gap-2 text-base">
          <PhoneCall className="h-4 w-4 text-primary" /> Live phone test
        </CardTitle>
        <CardDescription>
          Call a number you own or have permission to test. This is a real phone
          call and can use calling credits.
        </CardDescription>
      </CardHeader>
      <CardContent className="space-y-4">
        {started && (
          <div
            className="rounded-xl border border-border bg-surface-raised p-4 space-y-3"
            role="status"
            aria-live="polite"
          >
            <div className="flex flex-wrap items-center justify-between gap-2">
              <span className="text-sm font-semibold">Call status</span>
              <Badge
                variant={
                  status === "completed"
                    ? "success"
                    : status === "failed"
                      ? "danger"
                      : "secondary"
                }
              >
                {(status || "requested").replace(/_/g, " ")}
              </Badge>
            </div>
            <p className="text-xs text-muted-foreground">
              {stale
                ? "Latest status unavailable. Retrying; no call status has been inferred."
                : status === "in_progress"
                  ? "The provider reports an active call."
                  : terminal
                    ? "Call has ended. Review the actual call record for the outcome."
                    : "Awaiting the provider's updates."}
            </p>
            {detail?.duration_seconds != null && (
              <p className="text-xs">
                Reported duration: {detail.duration_seconds} seconds
              </p>
            )}
            {evidence && (
              <div className="space-y-1 rounded-lg border border-border/70 bg-background/50 p-3">
                <p className="text-xs font-semibold text-foreground">
                  {evidence.customerCount > 0
                    ? `${evidence.customerCount} customer turn${evidence.customerCount === 1 ? "" : "s"} transcribed`
                    : terminal ? "No customer turn was transcribed" : "Waiting for a customer transcript"}
                </p>
                {evidence.latestInput && (
                  <p className="text-xs text-muted-foreground">Latest saved listening check: {inputStatusLabel(evidence.latestInput.status)}</p>
                )}
                {terminal && evidence.customerCount === 0 && (
                  <p className="text-xs text-muted-foreground">Review the call record before retrying. A played greeting is not proof that the agent heard you.</p>
                )}
              </div>
            )}
            {active && canStop && (
              <EndCallButton key={started.call_id} workspaceId={workspaceId} callId={started.call_id} />
            )}
            <Link
              href={`/app/calls/${started.call_id}` as never}
              className="inline-flex items-center gap-1 text-sm font-medium text-primary hover:underline"
            >
              View call record <ExternalLink className="h-3.5 w-3.5" />
            </Link>
          </div>
        )}
        <TestDestinations
          workspaceId={workspaceId}
          disabled={active || calling}
          selected={destinationId}
          manual={toNumber}
          onChange={(id, number) => {
            setDestinationId(id);
            setToNumber(number);
            setAuthorized(false);
          }}
        />
        <div>
          <Label htmlFor="live-call-name">Customer name (optional)</Label>
          <Input
            id="live-call-name"
            placeholder="Test customer"
            value={customerName}
            onChange={(e) => setCustomerName(e.target.value)}
            disabled={active || calling}
            className="mt-1"
          />
        </div>
        <label className="flex items-start gap-2 text-sm text-muted-foreground">
          <input
            type="checkbox"
            checked={authorized}
            onChange={(e) => setAuthorized(e.target.checked)}
            disabled={active || calling}
            className="mt-1 h-4 w-4 accent-current"
          />
          <span>
            I own this number or have permission to place this test call.
          </span>
        </label>
        <div className="flex items-center justify-between text-sm" role="status">
          <span>
            {available === null ? <>Calling time unavailable. <button type="button" className="underline"
              onClick={() => setWalletAttempt(n => n + 1)}>Refresh</button></> : `${available} seconds available`}
          </span>
          <Link className="underline" href="/app/billing">Wallet</Link>
        </div>
        <Button
          onClick={call}
          loading={calling}
          disabled={active || (available == null || available <= 0) || !authorized || !ready}
          className="w-full font-semibold"
        >
          <PhoneCall className="mr-1.5 h-4 w-4" />{" "}
          {active ? "Awaiting call result" : "Place test call"}
        </Button>
      </CardContent>
    </Card>
  );
}
