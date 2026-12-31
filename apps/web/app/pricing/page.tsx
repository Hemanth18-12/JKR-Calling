import { COIN_TIERS } from "@jkr/contracts";
import { buttonVariants } from "@jkr/ui";
import Link from "next/link";

export default function PricingPage() {
  return (
    <div className="mx-auto max-w-4xl px-6 py-16">
      <div className="text-center">
        <Link href="/" className={buttonVariants({ variant: "ghost", size: "sm" })}>
          ← Back
        </Link>
        <h1 className="mt-6 font-display text-3xl font-semibold tracking-tight sm:text-4xl">Pricing</h1>
        <p className="mx-auto mt-3 max-w-xl text-muted-foreground">
          Simple coin-based calling: <strong>1 coin = 1 billed second</strong>. New verified accounts start with{" "}
          <strong>120 free calling seconds</strong>, used before paid coins.
        </p>
      </div>
      <div className="mt-10 grid gap-5 sm:grid-cols-3">
        {COIN_TIERS.map((tier) => (
          <div key={tier.id} className="flex flex-col justify-between rounded-2xl border border-border bg-surface p-6">
            <div>
              <p className="text-xs font-semibold uppercase tracking-wider text-muted-foreground">
                {tier.label ?? tier.id}
              </p>
              <p className="mt-2 font-display text-3xl font-bold">₹{tier.price_inr}</p>
              <p className="mt-2 text-sm text-foreground">
                <strong>{tier.total_coins.toLocaleString("en-IN")} coins</strong>
                {tier.bonus_coins > 0 ? ` (+${tier.bonus_coins} bonus)` : ""}
              </p>
              <p className="mt-1 text-xs text-muted-foreground">
                {Math.floor(tier.total_coins / 60)}m {tier.total_coins % 60}s connected talk time
              </p>
            </div>
            <Link href="/signup" className={buttonVariants({ variant: tier.id === "tier_250" ? "default" : "outline", className: "mt-6 w-full font-semibold" })}>
              Get started
            </Link>
          </div>
        ))}
      </div>
      <p className="mt-8 text-center text-xs text-muted-foreground">
        Manage recharges and view exact per-call deductions in <span className="font-mono">/app/billing</span> after signing in.
      </p>
    </div>
  );
}
