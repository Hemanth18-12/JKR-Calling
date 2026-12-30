import { ArrowRight, ArrowUpRight, AudioLines, Check } from "lucide-react";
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
    <div className="bg-[#faf8f0] text-[#161f2b]">
      <header className="border-b border-[#dedcd3]">
        <div className="mx-auto flex max-w-7xl items-center justify-between gap-2 px-5 py-5 sm:px-10">
          <Link href="/" className="flex items-center gap-2 font-display text-xl font-semibold tracking-tight sm:text-2xl">
            <span className="grid h-9 w-9 place-items-center rounded-xl bg-[#ffd348]"><AudioLines size={24} /></span>
            JKR<span className="-ml-1 hidden sm:inline">Calling</span>
          </Link>
          <nav aria-label="Main navigation" className="flex items-center gap-4 text-sm font-semibold sm:gap-8">
            <a href="#workflow" className="hidden hover:underline md:block">How it works</a>
            <a href="#pricing" className="hidden hover:underline sm:block">Pricing</a>
            <Link href="/login" className="hover:underline">Log in</Link>
            <Link href="/signup" className="rounded-lg bg-[#161f2b] px-4 py-3 text-white hover:bg-[#314253]">Get started</Link>
          </nav>
        </div>
      </header>
      <main>
        <section className="mx-auto grid max-w-7xl items-center gap-10 px-5 py-11 sm:px-10 sm:py-16 lg:grid-cols-[1fr_0.95fr] lg:gap-16 lg:py-24">
          <div>
            <h1 className="font-display text-[clamp(2.9rem,5.75vw,5.25rem)] font-medium leading-[1.02] tracking-[-0.045em]">
              Answer calls in<br className="hidden sm:block" /> your customer’s<br className="hidden sm:block" /> language.
            </h1>
            <p className="mt-6 max-w-md text-base leading-7 text-[#4c5663] sm:text-lg">
              Train an AI voice agent on your business. It can answer product questions, check availability and book appointments in Telugu, Hindi and English.
            </p>
            <div className="mt-7 flex flex-wrap items-center gap-4">
              <Link href="/signup" className="inline-flex items-center gap-3 rounded-lg bg-[#ffd348] px-5 py-3.5 text-sm font-bold hover:bg-[#ffca26]">
                Create your agent <ArrowRight size={18} />
              </Link>
              <InstallAppButton />
            </div>
            <p className="mt-4 flex items-center gap-2 text-sm text-[#4c5663]"><Check size={16} /> 120 free calling seconds for new verified accounts</p>
          </div>
          <LandingInteractive />
        </section>
        <section id="workflow" className="bg-[#eae8de]">
          <div className="mx-auto grid max-w-7xl items-center gap-9 px-5 py-14 sm:px-10 lg:grid-cols-2 lg:gap-20 lg:py-20">
            <Image src="/boutique.webp" unoptimized width={1200} height={900} alt="A boutique owner folding handloom fabrics" className="aspect-[4/3] w-full rounded-2xl object-cover" />
            <div>
              <h2 className="font-display text-4xl font-medium tracking-tight sm:text-5xl">Your first call</h2>
              <ol className="mt-6 divide-y divide-[#cccac0]">
                {[
                  ["Create an agent", "Choose a language and voice. Add your price list, opening hours or service guide."],
                  ["Try a conversation", "Ask a customer question in Test Lab. Check the answer against your documents."],
                  ["Publish and test by phone", "Call an authorized number, then review the transcript and listening checks."],
                ].map(([title, text], index) => (
                  <li key={title} className="flex gap-5 py-5">
                    <span className="font-mono text-sm leading-7 text-[#596270]">{index + 1}.</span>
                    <div><h3 className="text-xl font-semibold">{title}</h3><p className="mt-1 text-sm leading-6 text-[#4c5663]">{text}</p></div>
                  </li>
                ))}
              </ol>
              <Link href="/features" className="inline-flex items-center gap-2 text-sm font-bold hover:underline">Explore features <ArrowUpRight size={16} /></Link>
            </div>
          </div>
        </section>
        <section id="pricing" className="mx-auto grid max-w-7xl gap-8 px-5 py-16 sm:px-10 lg:grid-cols-2 lg:gap-20">
          <div>
            <h2 className="font-display text-4xl font-medium tracking-tight sm:text-5xl">Pay for call time</h2>
            <p className="mt-4 max-w-md text-base leading-7 text-[#4c5663]">One coin covers one billed second. Your free seconds are used first. You can recharge from your wallet whenever you need more time.</p>
            <Link href="/pricing" className="mt-6 inline-flex items-center gap-2 text-sm font-bold hover:underline">See pricing details <ArrowUpRight size={16} /></Link>
          </div>
          <table className="w-full text-left text-sm">
            <thead className="text-[#4c5663]"><tr>{["Plan", "Price", "Coins", "Call time"].map(label => <th className="pb-4 font-medium" key={label}>{label}</th>)}</tr></thead>
            <tbody>{packages.map(([name, price, coins, time]) => (
              <tr key={name} className="border-t border-[#dedcd3]"><th className="py-5 font-semibold">{name}</th><td>{price}</td><td>{coins}</td><td>{time}</td></tr>
            ))}</tbody>
          </table>
        </section>
      </main>
      <footer className="border-t border-[#dedcd3]">
        <div className="mx-auto flex max-w-7xl flex-wrap justify-between gap-4 px-5 py-6 text-sm sm:px-10">
          <span>© {new Date().getFullYear()} JKR Calling</span>
          <Link href="/security" className="hover:underline">Safety &amp; privacy</Link>
        </div>
      </footer>
    </div>
  );
}
