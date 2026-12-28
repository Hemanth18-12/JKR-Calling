"use client";

import { Download } from "lucide-react";
import * as React from "react";

interface InstallPromptEvent extends Event {
  prompt: () => Promise<{ outcome: "accepted" | "dismissed" }>;
}

const InstallContext = React.createContext<(() => Promise<void>) | null>(null);

export function PwaProvider({ children }: { children: React.ReactNode }) {
  const [prompt, setPrompt] = React.useState<InstallPromptEvent | null>(null);
  const promptRef = React.useRef<InstallPromptEvent | null>(null);

  React.useEffect(() => {
    const onPrompt = (event: Event) => {
      // Capture the browser's native prompt for the explicit install action.
      event.preventDefault();
      promptRef.current = event as InstallPromptEvent;
      setPrompt(promptRef.current);
    };
    const onInstalled = () => { promptRef.current = null; setPrompt(null); };
    window.addEventListener("beforeinstallprompt", onPrompt);
    window.addEventListener("appinstalled", onInstalled);
    if (process.env.NODE_ENV === "production" && window.isSecureContext && "serviceWorker" in navigator) {
      void navigator.serviceWorker.register("/jkr-sw.js", { scope: "/", updateViaCache: "none" }).catch(() => {
        // Installation is optional. Normal website functionality stays available.
      });
    }
    return () => {
      window.removeEventListener("beforeinstallprompt", onPrompt);
      window.removeEventListener("appinstalled", onInstalled);
    };
  }, []);

  const requestInstall = React.useCallback(async () => {
    const available = promptRef.current;
    if (!available) return;
    promptRef.current = null;
    setPrompt(null);
    try {
      await available.prompt();
    } catch {
      // Browser menu remains available if a captured prompt expires.
    }
  }, []);

  return <InstallContext.Provider value={prompt ? requestInstall : null}>{children}</InstallContext.Provider>;
}

export function InstallAppButton({ className = "" }: { className?: string }) {
  const requestInstall = React.useContext(InstallContext);

  // A native prompt is usable once. If the browser doesn't offer it, install
  // remains accessible via its menu (documented in docs/MOBILE_WEB_APP.md).
  if (!requestInstall) return null;
  return (
    <button
      type="button"
      className={"inline-flex min-h-11 items-center justify-center gap-2 rounded-lg border border-border/80 px-3 text-xs font-semibold hover:border-primary/40 focus-visible:ring-2 focus-visible:ring-primary " + className}
      onClick={() => void requestInstall()}
    >
      <Download className="h-4 w-4" aria-hidden="true" /> Install app
    </button>
  );
}
