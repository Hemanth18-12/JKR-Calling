"use client";

import { callsApi } from "@jkr/sdk";
import { Button } from "@jkr/ui";
import { PhoneOff } from "lucide-react";
import * as React from "react";

export function EndCallButton({ workspaceId, callId }: { workspaceId: string; callId: string }) {
  const [state, setState] = React.useState<"ready" | "sending" | "pending">("ready");
  const [error, setError] = React.useState("");
  const locked = React.useRef(false);

  async function end() {
    if (locked.current) return;
    locked.current = true;
    setState("sending");
    setError("");
    try {
      await callsApi.terminate(workspaceId, callId);
      // Only a later status update or event can establish the terminal state.
      setState("pending");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not confirm the end request.");
      setState("ready");
      locked.current = false;
    }
  }

  return (
    <div className="min-w-0 space-y-2">
      <Button size="sm" type="button" variant="destructive" disabled={state !== "ready"}
        loading={state === "sending"} onClick={end}>
        <PhoneOff className="h-4 w-4" />
        {state === "pending" ? "End requested" : "End call"}
      </Button>
      {state === "pending" && <p className="text-xs text-muted-foreground" role="status">
        Waiting for final status. The call may still be connected.
      </p>}
      {error && <p role="alert" className="break-words text-xs text-danger">
        {error} Check the current call status before retrying.
      </p>}
    </div>
  );
}
