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
  const usage =
    usageRes.status === "fulfilled"
      ? usageRes.value
      : { usage_by_type: [], total_calls: 0, total_call_seconds: 0, campaign_budgets: [] };
  const wallet =
    walletRes.status === "fulfilled"
      ? walletRes.value
      : {
          workspace_id: workspace.id,
          balance_coins: 0,
          trial_seconds_remaining: 0,
          reserved_seconds: 0,
          available_seconds: 0,
          total_recharged_coins: 0,
          total_spent_coins: 0,
        };
  const requests = requestsRes.status === "fulfilled" ? requestsRes.value : [];
  const transactions = transactionsRes.status === "fulfilled" ? transactionsRes.value : [];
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
      <CoinsWallet
        workspaceId={workspace.id}
        initialWallet={wallet}
        initialRequests={requests}
        initialTransactions={transactions}
      />

      <div className="border-t border-border/80 pt-6">
        <h2 className="text-lg font-semibold tracking-tight text-foreground mb-4">
          Telemetry &amp; Provider Metrics
        </h2>
        <UsageSummaryView usage={usage} />
      </div>
    </div>
  );
}
