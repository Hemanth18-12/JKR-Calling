import { billingApi, coinsApi } from "@jkr/sdk";
import { notFound } from "next/navigation";

import { CoinsWallet } from "@/components/coins-wallet";
import { UsageSummaryView } from "@/components/usage-summary";
import { getActiveWorkspaceContext } from "@/lib/session";

export default async function BillingPage() {
  const { workspace, cookieHeader } = await getActiveWorkspaceContext();
  if (!workspace) notFound();

  const [usageRes, walletRes, requestsRes, transactionsRes] = await Promise.allSettled([
    billingApi.usage(workspace.id, { cookieHeader }),
    coinsApi.getWallet(workspace.id, { cookieHeader }),
    coinsApi.getTopupRequests(workspace.id, { cookieHeader }),
    coinsApi.getTransactions(workspace.id, { cookieHeader }),
  ]);
  const usage = usageRes.status === "fulfilled" ? usageRes.value : null;
  const wallet = walletRes.status === "fulfilled" ? walletRes.value : null;
  const requests = requestsRes.status === "fulfilled" ? requestsRes.value : null;
  const transactions = transactionsRes.status === "fulfilled" ? transactionsRes.value : null;
  const partialFailure =
    usageRes.status === "rejected" ||
    walletRes.status === "rejected" ||
    requestsRes.status === "rejected" ||
    transactionsRes.status === "rejected";

  return (
    <div className="space-y-8 p-4 sm:p-8">
      <div>
        <h1 className="font-display text-3xl font-semibold tracking-tight sm:text-4xl">Wallet &amp; billing</h1>
        <p className="text-sm text-muted-foreground">
          Top up AI calling coins via UPI QR payment, track usage deductions, and monitor campaign telemetry.
        </p>
      </div>
      {partialFailure && (
        <p role="alert" className="rounded-xl border border-amber-500/40 bg-amber-500/10 p-3 text-xs text-amber-300">
          Some billing data could not be loaded right now. Please refresh to view the latest balance and history.
        </p>
      )}

      {/* Part 1 & 2: Coin Wallet, QR Payment, and Transactions */}
      {wallet && <CoinsWallet
        workspaceId={workspace.id}
        initialWallet={wallet}
        initialRequests={requests}
        initialTransactions={transactions}
      />}

      {usage && <div className="border-t border-border/80 pt-6">
        <h2 className="text-lg font-semibold tracking-tight text-foreground mb-4">
          Telemetry &amp; Provider Metrics
        </h2>
        <UsageSummaryView usage={usage} />
      </div>}
    </div>
  );
}
