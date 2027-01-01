import { ArrowRight, ArrowUpRight, Check } from "lucide-react";
import { ThemeToggle } from "@/components/theme-toggle";
import { BrandMark } from "@/components/brand-mark";
import Image from "next/image";
import Link from "next/link";
import { LandingInteractive } from "@/components/landing/landing-interactive";
import { InstallAppButton } from "@/components/pwa-provider";

const packages = [
  ["Starter", "₹100", "300", "5 min"],
  ["Growth", "₹250", "850", "14 min 10 sec"],
  ["Pro Value", "₹400", "1,350", "22 min 30 sec"],
];

export default function LandingPage() {
  return (
    <div className="landing">
      <header className="border-b border-border">
        <div className="mx-auto flex max-w-7xl items-center justify-between gap-2 px-4 py-4 sm:px-8">
          <Link href="/" aria-label="JKR Calling" className="flex items-center gap-2 font-display text-xl font-semibold tracking-tight">
            <BrandMark />JKR <span className="-ml-1 hidden sm:inline">Calling</span>
          </Link>
          <nav aria-label="Main navigation" className="flex items-center gap-2 text-sm font-semibold sm:gap-6">
            <a href="#workflow" className="hidden hover:text-primary md:block">How it works</a>
            <Link href="/features" className="hidden hover:text-primary md:block">Features</Link>
            <a href="#pricing" className="hidden hover:text-primary sm:block">Pricing</a>
            <ThemeToggle className="!h-11 !w-11" />
            <Link href="/login" className="inline-flex h-11 items-center px-1 hover:text-primary">Log in</Link>
            <Link href="/signup" className="inline-flex min-h-11 items-center rounded-lg border border-border bg-surface px-3 hover:border-primary">Get started</Link>
          </nav>
        </div>
      </header>
      <main>
        <section className="mx-auto grid max-w-7xl items-center gap-8 px-4 py-12 sm:px-8 md:py-16 lg:grid-cols-[1fr_1.05fr] lg:gap-12 lg:py-20">
          <div>
            <p className="flex items-center gap-3 font-mono text-xs font-medium uppercase tracking-[.14em] text-primary">
              <span className="h-px w-8 bg-current" /> AI phone agents for India
            </p>
            <h1 className="mt-6 font-display text-[clamp(2.5rem,6vw,5.25rem)] font-semibold leading-[1.04] tracking-[-.045em]">
              Every call, <br />in their <br /><span className="text-primary">language.</span>
            </h1>
            <p className="mt-6 max-w-md text-base leading-7 text-muted-foreground">
              Your AI receptionist answers questions and books appointments in Telugu, Hindi and English. Teach it your services, prices and opening hours.
            </p>
            <div className="mt-8 flex flex-wrap items-center gap-4">
              <Link href="/signup" className="inline-flex min-h-12 items-center gap-4 rounded-lg bg-primary px-6 text-sm font-bold text-primary-foreground">
                Create your agent <ArrowRight size={18} />
              </Link>
              <a href="#demo" className="inline-flex min-h-12 items-center gap-2 px-1 font-semibold hover:text-primary">Try the demo <ArrowUpRight size={17} /></a>
            </div>
            <p className="mt-4 flex items-center gap-2 text-xs leading-5 text-muted-foreground"><Check className="shrink-0 text-primary" size={16} /> 120 free calling seconds for new verified accounts</p>
          </div>
          <LandingInteractive />
        </section>
        <section id="workflow" className="border-y border-border bg-surface/80">
          <div className="mx-auto grid max-w-7xl items-center gap-8 px-4 py-12 sm:px-8 lg:grid-cols-2 lg:gap-20 lg:py-20">
            <Image src="/boutique.webp" unoptimized width={1200} height={900} alt="A boutique owner folding handloom fabrics" className="aspect-[4/3] w-full rounded-2xl object-cover" />
            <div>
              <h2 className="font-display text-[2rem] font-semibold tracking-tight">From signup to your first call</h2>
              <ol className="mt-6 divide-y divide-border">
                {[
                  ["Create an agent", "Choose a language and voice. Add your price list, opening hours or service guide."],
                  ["Test your answers", "Ask a customer question in Test Lab. Check the answer against your documents."],
                  ["Publish and test by phone", "Call an authorized number, then review the transcript and listening checks."],
                ].map(([title, text], index) => (
                  <li key={title} className="flex gap-4 py-6">
                    <span className="font-mono text-sm leading-7 text-primary">0{index + 1}</span>
                    <div><h3 className="text-xl font-semibold">{title}</h3><p className="mt-1 text-sm leading-6 text-muted-foreground">{text}</p></div>
                  </li>
                ))}
              </ol>
              <Link href="/features" className="inline-flex items-center gap-2 min-h-11 text-sm font-bold text-primary hover:underline">Explore features <ArrowUpRight size={16} /></Link>
            </div>
          </div>
        </section>
        <section id="pricing" className="mx-auto grid max-w-7xl gap-8 px-4 py-16 sm:px-8 lg:grid-cols-2 lg:gap-20">
          <div>
            <h2 className="font-display text-[2rem] font-semibold tracking-tight">Pay for call time</h2>
            <p className="mt-4 max-w-md text-sm leading-7 text-muted-foreground">One coin covers one billed second. Your free seconds are used first. You can recharge from your wallet whenever you need more time.</p>
            <Link href="/pricing" className="mt-6 inline-flex items-center gap-2 min-h-11 text-sm font-bold text-primary hover:underline">See pricing details <ArrowUpRight size={16} /></Link>
          </div>
          <table className="w-full text-left text-sm">
            <thead className="text-muted-foreground"><tr>{["Plan", "Price", "Coins", "Call time"].map(label => <th className="pb-4 font-medium" key={label}>{label}</th>)}</tr></thead>
            <tbody>{packages.map(([name, price, coins, time]) => (
              <tr key={name} className="border-t border-border"><th className="py-5 font-semibold">{name}</th><td>{price}</td><td>{coins}</td><td>{time}</td></tr>
            ))}</tbody>
          </table>
        </section>
      </main>
      <footer className="border-t border-border">
        <div className="mx-auto flex max-w-7xl flex-wrap justify-between gap-4 px-4 py-6 text-sm sm:px-8">
          <InstallAppButton />
          <span>© {new Date().getFullYear()} JKR Calling</span>
          <Link href="/security" className="hover:underline">Safety &amp; privacy</Link>
        </div>
      </footer>
    </div>
  );
}
