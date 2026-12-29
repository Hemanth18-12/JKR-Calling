import { ArrowRight, FileText, PhoneCall, UploadCloud } from "lucide-react";
import Link from "next/link";

const actions = [
  { label: "Live console", description: "Manage authorized real calls", href: "/app/calls/live", icon: PhoneCall },
  { label: "Import contacts", description: "Add an opted-in contact list", href: "/app/contacts", icon: UploadCloud },
  { label: "Business knowledge", description: "Manage documents and FAQs", href: "/app/knowledge/documents", icon: FileText },
];

// Navigation only. Do not suggest a provider is healthy unless its diagnostics report it.
export function DashboardLiveTicker() {
  return (
    <div id="tour-quick-actions" className="grid gap-3 sm:grid-cols-3">
      {actions.map(({ label, description, href, icon: Icon }) => (
        <Link key={href} href={href as never} className="group flex items-center gap-3 rounded-2xl border border-border bg-surface p-4 transition-colors hover:border-primary/40">
          <span className="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl bg-surface-raised text-primary"><Icon className="h-5 w-5" /></span>
          <span className="min-w-0 flex-1"><span className="block text-sm font-semibold">{label}</span><span className="mt-1 block text-xs text-muted-foreground">{description}</span></span>
          <ArrowRight className="h-4 w-4 shrink-0 text-muted-foreground group-hover:text-primary" />
        </Link>
      ))}
    </div>
  );
}
