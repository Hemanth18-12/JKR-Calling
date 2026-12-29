import { buttonVariants } from "@jkr/ui";
import { ArrowRight, ArrowUpRight, CalendarCheck, Check, Globe2, Headphones, MessageCircle, PhoneCall, ShieldCheck, Zap } from "lucide-react";
import Link from "next/link";
import { LandingInteractive } from "@/components/landing/landing-interactive";
import { InstallAppButton } from "@/components/pwa-provider";

const FEATURES = [
  { icon: PhoneCall, title: "Customer calls", description: "Create agents for sales, service inquiries, follow-ups, and customer support." },
  { icon: Globe2, title: "Speak their language", description: "Choose Telugu, Hindi, English, or conversational Telugu-English and Hindi-English." },
  { icon: CalendarCheck, title: "Appointment workflows", description: "Check availability, confirm bookings, and configure follow-up messages." },
  { icon: ShieldCheck, title: "Test before you dial", description: "Review conversations in a simulated test lab before placing an authorized phone call." },
];

const PACKAGES = [
  { name: "Starter", price: "₹100", coins: "300", time: "5 min", features: ["300 talk-time coins", "A simple way to try your workflow"] },
  { name: "Growth", price: "₹250", coins: "850", time: "14 min 10 sec", features: ["800 base + 50 bonus coins", "For more frequent phone tests and calls"] },
  { name: "Pro Value", price: "₹400", coins: "1,350", time: "22 min 30 sec", features: ["1,350 talk-time coins", "For a larger call budget"] },
];

export default function LandingPage() {
  return (
    <div className="min-h-screen overflow-x-hidden bg-background text-foreground">
      <header className="sticky top-0 z-20 border-b border-border/70 bg-background/95 backdrop-blur">
        <div className="mx-auto flex max-w-6xl items-center justify-between gap-3 px-4 py-3 sm:px-6 sm:py-4">
          <Link href="/" className="flex shrink-0 items-center gap-2 font-display font-bold tracking-tight">
            <span className="flex h-9 w-9 items-center justify-center rounded-xl bg-primary text-primary-foreground"><Zap className="h-5 w-5 fill-current" /></span>
            <span>JKR<span className="hidden sm:inline"> Calling</span></span>
          </Link>
          <nav aria-label="Main navigation" className="flex items-center gap-1 sm:gap-3">
            <a href="#pricing" className="hidden px-3 py-2 text-sm font-medium text-muted-foreground hover:text-foreground sm:inline-block">Pricing</a>
            <Link href="/login" className={buttonVariants({ variant: "ghost", size: "sm" })}>Log in</Link>
            <Link href="/signup" className={buttonVariants({ size: "sm" })}>Get started <ArrowRight className="ml-1 h-4 w-4" /></Link>
          </nav>
        </div>
      </header>
      <main>
        <section className="relative isolate overflow-hidden border-b border-border/40">
          <div className="pointer-events-none absolute -right-40 -top-40 -z-10 h-[36rem] w-[36rem] rounded-full bg-primary/10 blur-[100px]" aria-hidden="true" />
          <div className="mx-auto grid max-w-6xl items-center gap-10 px-4 pb-12 pt-12 sm:px-6 sm:pb-20 sm:pt-20 lg:grid-cols-[1fr_0.95fr]">
            <div>
              <div className="mb-5 flex items-center gap-2 text-sm font-medium text-primary"><span className="h-2 w-2 rounded-full bg-primary" /> AI voice for Indian businesses</div>
              <h1 className="font-display max-w-[15ch] text-4xl font-bold leading-[1.08] tracking-tight sm:text-5xl lg:text-6xl">
                Better customer conversations, <span className="text-primary">one call at a time.</span>
              </h1>
              <p className="mt-5 max-w-lg text-base leading-relaxed text-muted-foreground sm:text-lg">
                Build a voice agent that understands your business. Talk to customers in their preferred language, answer questions, coordinate appointments, and keep track of every conversation.
              </p>
              <div className="mt-7 flex flex-wrap items-center gap-3">
                <Link href="/signup" className={buttonVariants({ size: "lg" })}>Create your agent <ArrowRight className="ml-2 h-4 w-4" /></Link>
                <a href="#preview" className={buttonVariants({ size: "lg", variant: "outline" })}>See how it works</a>
                <InstallAppButton />
              </div>
              <div className="mt-8 flex flex-wrap gap-2 text-sm text-muted-foreground">
                {["తెలుగు", "हिन्दी", "English", "Mixed language"].map(label => <span className="rounded-full border border-border px-3 py-1.5" key={label}>{label}</span>)}
              </div>
            </div>
            <div id="preview" className="scroll-mt-24"><LandingInteractive /></div>
          </div>
        </section>

        <section className="mx-auto max-w-6xl px-4 py-14 sm:px-6 sm:py-20">
          <div className="flex flex-wrap items-end justify-between gap-3">
            <div><h2 className="font-display text-2xl font-bold tracking-tight sm:text-3xl">One workspace for your calls</h2>
              <p className="mt-2 max-w-xl text-sm text-muted-foreground sm:text-base">Manage agents, knowledge, customer conversations, and follow-ups in one place.</p></div>
            <Link href="/security" className="flex items-center gap-1 text-sm font-medium text-primary">Safety and privacy <ArrowUpRight className="h-4 w-4" /></Link>
          </div>
          <div className="mt-7 grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
            {FEATURES.map(({ icon: Icon, title, description }) => (
              <article key={title} className="rounded-2xl border border-border bg-surface p-5 transition-colors hover:border-primary/40">
                <div className="mb-5 flex h-11 w-11 items-center justify-center rounded-xl bg-primary/10 text-primary"><Icon className="h-5 w-5" /></div>
                <h3 className="font-display text-base font-semibold">{title}</h3>
                <p className="mt-2 text-sm leading-relaxed text-muted-foreground">{description}</p>
              </article>
            ))}
          </div>
        </section>
        <section className="border-y border-border/60 bg-surface/60">
          <div className="mx-auto max-w-6xl px-4 py-12 sm:px-6 sm:py-16">
            <h2 className="font-display text-2xl font-bold tracking-tight sm:text-3xl">From setup to your first conversation</h2>
            <div className="mt-7 grid gap-4 md:grid-cols-3">
              {[
                { icon: Headphones, title: "Configure an agent", body: "Add your business information, choose a voice and language, and publish an agent." },
                { icon: MessageCircle, title: "Try a mock conversation", body: "Check common questions in Test Lab. Then use the separate authorized phone test when ready." },
                { icon: CalendarCheck, title: "Review and follow up", body: "Inspect transcripts, listening checks, outcomes and backend timings. Connect supported booking and messaging providers." },
              ].map(({ icon: Icon, title, body }) => <article key={title} className="rounded-2xl border border-border bg-background p-5">
                <Icon className="mb-4 h-6 w-6 text-primary" /><h3 className="font-semibold">{title}</h3><p className="mt-2 text-sm leading-relaxed text-muted-foreground">{body}</p>
              </article>)}
            </div>
          </div>
        </section>
        <section id="pricing" className="mx-auto max-w-6xl scroll-mt-24 px-4 py-14 sm:px-6 sm:py-20">
          <h2 className="font-display text-2xl font-bold tracking-tight sm:text-3xl">Recharge as you need</h2>
          <p className="mt-2 max-w-xl text-sm text-muted-foreground">One coin corresponds to one billed call second. Review the current balance, rates, payment details and applicable provider charges in your workspace.</p>
          <div className="mt-7 grid gap-4 md:grid-cols-3">
            {PACKAGES.map(tier => <article key={tier.name} className={`flex flex-col rounded-2xl border bg-surface p-5 sm:p-6 ${tier.name === "Growth" ? "border-primary/70" : "border-border"}`}>
              <h3 className="text-base font-semibold">{tier.name}</h3>
              <div className="mt-3 flex items-baseline gap-2"><span className="font-display text-4xl font-bold tracking-tight">{tier.price}</span><span className="text-sm text-muted-foreground">recharge</span></div>
              <p className="mt-2 text-sm font-semibold text-primary">{tier.coins} coins · {tier.time}</p>
              <ul className="my-6 flex-1 space-y-3">{tier.features.map(feature => <li key={feature} className="flex gap-2 text-sm text-muted-foreground"><Check className="h-4 w-4 shrink-0 text-primary" />{feature}</li>)}</ul>
              <Link href="/signup" className={buttonVariants({ variant: tier.name === "Growth" ? "default" : "outline", className: "w-full" })}>Get started</Link>
            </article>)}
          </div>
        </section>
      </main>
      <footer className="border-t border-border bg-surface/40">
        <div className="mx-auto flex max-w-6xl flex-wrap items-center justify-between gap-3 px-4 py-6 text-xs text-muted-foreground sm:px-6">
          <span>© {new Date().getFullYear()} JKR Calling.</span>
          <div className="flex items-center gap-4"><Link href="/security">Safety &amp; privacy</Link><Link href="/pricing">Pricing</Link></div>
        </div>
      </footer>
    </div>
  );
}
