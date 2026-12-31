"use client";

import type { MeResponse, WorkspaceListItem } from "@jkr/contracts";
import { authApi, coinsApi } from "@jkr/sdk";
import { Button, useToast } from "@jkr/ui";
import {
  BarChart3, Bot, Calendar, ChevronDown, ChevronLeft, ChevronRight,
  Coins, Gauge, Handshake, Home, Megaphone, Menu, MessageSquareText, Phone,
  PhoneCall, Plug, Settings, ShieldCheck, Sparkles, Users, X,
} from "lucide-react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import * as React from "react";

import { activeNavigationHref } from "@/lib/app-navigation";
import { BackButton } from "./back-button";
import { CommandPalette } from "./command-palette";
import { FaqChatbox } from "./faq-chatbox";
import { GuidedTourProvider, GuidedTourPlayer, StartTourButton } from "./guided-tour";
import { PendingInvitationsBanner } from "./pending-invitations-banner";
import { ThemeToggle } from "./theme-toggle";
import { InstallAppButton } from "./pwa-provider";

interface NavItem {
  label: string;
  href: string;
  icon: React.ComponentType<{ className?: string }>;
}

interface NavGroup {
  label: string;
  items: NavItem[];
}

const NAV_GROUPS: NavGroup[] = [
  {
    label: "Workspace",
    items: [
      { label: "Dashboard", href: "/app/dashboard", icon: Home },
      { label: "Agents", href: "/app/agents", icon: Bot },
      { label: "Calls", href: "/app/calls", icon: Phone },
      { label: "Live console", href: "/app/calls/live", icon: PhoneCall },
      { label: "Campaigns", href: "/app/campaigns", icon: Megaphone },
      { label: "Contacts", href: "/app/contacts", icon: Users },
      { label: "Knowledge", href: "/app/knowledge/documents", icon: MessageSquareText },
    ],
  },
  {
    label: "Operations",
    items: [
      { label: "Appointments", href: "/app/appointments", icon: Calendar },
      { label: "Follow-ups", href: "/app/follow-ups", icon: MessageSquareText },
      { label: "Handoffs", href: "/app/handoffs", icon: Handshake },
      { label: "Analytics", href: "/app/analytics", icon: BarChart3 },
      { label: "Website widget", href: "/app/widget", icon: Sparkles },
    ],
  },
  {
    label: "Administration",
    items: [
      { label: "Wallet & billing", href: "/app/billing", icon: Coins },
      { label: "Integrations", href: "/app/integrations", icon: Plug },
      { label: "Compliance", href: "/app/compliance", icon: ShieldCheck },
      { label: "Usage", href: "/app/usage", icon: Gauge },
      { label: "Team", href: "/app/team", icon: Users },
      { label: "Settings", href: "/app/settings", icon: Settings },
    ],
  },
];

const MOBILE_NAV_TABS: NavItem[] = [
  { label: "Home", href: "/app/dashboard", icon: Home },
  { label: "Agents", href: "/app/agents", icon: Bot },
  { label: "Calls", href: "/app/calls", icon: Phone },
  { label: "Bookings", href: "/app/appointments", icon: Calendar },
  { label: "Wallet", href: "/app/billing", icon: Coins },
];

function BrandMark() {
  return (
    <span className="flex h-9 w-9 shrink-0 items-center justify-center rounded-xl bg-primary text-primary-foreground" aria-hidden="true">
      <span className="flex h-6 items-center gap-[2px]">
        {[6, 13, 22, 15, 10, 5].map((h, i) => (
          <span key={i} className="w-[2.5px] rounded-full bg-current" style={{ height: h }} />
        ))}
      </span>
    </span>
  );
}

function NavLinks({ groups, selected, compact = false, mobile = false, onNavigate }: {
  groups: NavGroup[];
  selected: string | null;
  compact?: boolean;
  mobile?: boolean;
  onNavigate?: () => void;
}) {
  const labels = mobile ? "block" : compact ? "sr-only" : "sr-only lg:not-sr-only";
  return (
    <nav aria-label={mobile ? "All navigation" : "Workspace navigation"} className="min-h-0 flex-1 space-y-5 overflow-y-auto overscroll-contain px-3 py-4">
      {groups.map((group) => (
        <div key={group.label}>
          <p className={`${labels} mb-1.5 px-2 text-[11px] font-semibold text-muted-foreground`}>{group.label}</p>
          <ul className="space-y-1">
            {group.items.map(item => {
              const active = selected === item.href;
              const Icon = item.icon;
              return (
                <li key={item.href}>
                  <Link
                    href={item.href as never}
                    onClick={onNavigate}
                    aria-current={active ? "page" : undefined}
                    aria-label={item.label}
                    title={item.label}
                    className={`flex min-h-11 items-center gap-3 rounded-xl px-2.5 text-sm font-medium transition-colors ${mobile ? "justify-start" : compact ? "justify-center" : "justify-center lg:justify-start"} ${active ? "bg-primary/10 font-semibold text-foreground ring-1 ring-inset ring-primary/40" : "text-muted-foreground hover:bg-surface-raised hover:text-foreground"}`}
                  >
                    <Icon className={`h-5 w-5 shrink-0 ${active ? "text-primary" : ""}`} />
                    <span className={`${labels} flex-1 truncate`}>{item.label}</span>
                    {active && <span className={`${mobile ? "block" : compact ? "hidden" : "hidden lg:block"} h-1.5 w-1.5 shrink-0 rounded-full bg-primary`} aria-hidden="true" />}
                  </Link>
                </li>
              );
            })}
          </ul>
        </div>
      ))}
    </nav>
  );
}

export function AppShell({ me, workspaces, activeWorkspaceId, children }: {
  me: MeResponse;
  workspaces: WorkspaceListItem[];
  activeWorkspaceId: string | null;
  children: React.ReactNode;
}) {
  const pathname = usePathname();
  const { toast } = useToast();
  const [collapsed, setCollapsed] = React.useState(false);
  const [mobileDrawerOpen, setMobileDrawerOpen] = React.useState(false);
  const [switching, setSwitching] = React.useState(false);
  const [loggingOut, setLoggingOut] = React.useState(false);
  const [wallet, setWallet] = React.useState<{ workspaceId: string; balance: number | null; failed: boolean } | null>(null);
  const drawerRef = React.useRef<HTMLDialogElement>(null);
  const menuRef = React.useRef<HTMLButtonElement>(null);
  const activeWorkspace = workspaces.find(w => w.id === activeWorkspaceId) ?? workspaces[0];
  const workspaceId = activeWorkspace?.id;

  React.useEffect(() => { setMobileDrawerOpen(false); }, [pathname]);
  React.useEffect(() => {
    const desktop = window.matchMedia("(min-width: 768px)");
    const closeDrawer = () => { if (desktop.matches) setMobileDrawerOpen(false); };
    desktop.addEventListener("change", closeDrawer);
    return () => desktop.removeEventListener("change", closeDrawer);
  }, []);
  React.useEffect(() => {
    const drawer = drawerRef.current;
    if (!drawer) return;
    if (mobileDrawerOpen && !drawer.open) {
      drawer.showModal();
      const menuButton = menuRef.current;
      const oldOverflow = document.body.style.overflow;
      document.body.style.overflow = "hidden";
      return () => {
        drawer.close();
        document.body.style.overflow = oldOverflow;
        menuButton?.focus();
      };
    }
  }, [mobileDrawerOpen]);

  const [walletRevision, refreshWallet] = React.useReducer((n: number) => n + 1, 0);
  React.useEffect(() => {
    window.addEventListener("jkr-wallet-changed", refreshWallet);
    return () => window.removeEventListener("jkr-wallet-changed", refreshWallet);
  }, []);

  React.useEffect(() => {
    if (!workspaceId) return;
    let cancelled = false;
    setWallet({ workspaceId, balance: null, failed: false });
    coinsApi.getWallet(workspaceId)
      .then(w => { if (!cancelled) setWallet({ workspaceId, balance: w.available_seconds, failed: false }); })
      .catch(() => { if (!cancelled) setWallet({ workspaceId, balance: null, failed: true }); });
    return () => { cancelled = true; };
  }, [workspaceId, pathname, walletRevision]);

  const navGroups = React.useMemo(() => me.user.is_platform_super_admin ? [
    ...NAV_GROUPS,
    { label: "Platform admin", items: [
      { label: "Verify coins", href: "/app/admin/coins", icon: ShieldCheck },
      { label: "Admin console", href: "/admin", icon: ShieldCheck },
    ] },
  ] : NAV_GROUPS, [me.user.is_platform_super_admin]);

  const allItems = navGroups.flatMap(group => group.items);
  const selected = activeNavigationHref(pathname, allItems.map(item => item.href));
  const selectedLabel = allItems.find(item => item.href === selected)?.label;
  const selectedMobile = activeNavigationHref(pathname, MOBILE_NAV_TABS.map(item => item.href));
  const currentWallet = wallet?.workspaceId === workspaceId ? wallet : null;
  const coinLabel = currentWallet?.balance != null ? currentWallet.balance.toLocaleString("en-IN") : "—";
  const coinDescription = !workspaceId ? "No workspace" : currentWallet?.failed ? "Balance unavailable" : currentWallet?.balance == null ? "Loading balance" : `${coinLabel} seconds available`;

  const handleLogout = async () => {
    if (loggingOut) return;
    setLoggingOut(true);
    try {
      await authApi.logout();
      window.location.href = "/login";
    } catch {
      toast({ title: "Could not log out", description: "Please try again.", variant: "danger" });
      setLoggingOut(false);
    }
  };
  const handleSwitchWorkspace = async (id: string) => {
    if (switching || id === workspaceId) return;
    setSwitching(true);
    try {
      await authApi.setActiveWorkspace(id);
      window.location.href = "/app/dashboard";
    } catch {
      toast({ title: "Workspace switch failed", description: "Please try again.", variant: "danger" });
      setSwitching(false);
    }
  };

  const account = (
    <div className="flex min-w-0 items-center gap-2.5">
      <span className="flex h-9 w-9 shrink-0 items-center justify-center rounded-full bg-surface-raised font-semibold text-foreground ring-1 ring-border">
        {me.user.full_name?.charAt(0)?.toUpperCase() ?? "U"}
      </span>
      <div className="min-w-0 flex-1">
        <p className="truncate text-sm font-semibold">{me.user.full_name ?? "User"}</p>
        <p className="truncate text-xs text-muted-foreground">{me.user.email}</p>
      </div>
    </div>
  );

  return (
    <GuidedTourProvider>
      <div className="jkr-app-shell flex min-h-screen overflow-x-clip bg-background text-foreground">
        <a href="#app-main" className="sr-only focus:not-sr-only focus:fixed focus:left-4 focus:top-4 focus:z-[100] focus:rounded-lg focus:bg-surface focus:p-3">Skip to content</a>

        <aside className={`sticky top-0 hidden h-[100dvh] shrink-0 flex-col border-r border-border bg-surface md:flex ${collapsed ? "w-[72px]" : "w-[72px] lg:w-64"}`}>
          <div className="flex h-16 shrink-0 items-center justify-center gap-2 border-b border-border px-3 lg:justify-between">
            <Link href="/app/dashboard" className="flex min-w-0 items-center gap-2.5" aria-label="JKR Calling home">
              <BrandMark />
              {!collapsed && <span className="hidden truncate font-display text-lg font-semibold tracking-tight lg:block">JKR Calling</span>}
            </Link>
            {!collapsed && <button type="button" onClick={() => setCollapsed(true)} aria-label="Collapse sidebar" className="hidden h-8 w-8 shrink-0 items-center justify-center rounded-lg text-muted-foreground hover:bg-surface-raised lg:flex"><ChevronLeft className="h-4 w-4" /></button>}
          </div>
          {collapsed && <button type="button" onClick={() => setCollapsed(false)} aria-label="Expand sidebar" className="mx-auto mt-2 hidden h-9 w-9 items-center justify-center rounded-xl text-muted-foreground hover:bg-surface-raised lg:flex"><ChevronRight className="h-4 w-4" /></button>}
          <NavLinks groups={navGroups} selected={selected} compact={collapsed} />
          {!collapsed && (
            <div className="hidden shrink-0 space-y-3 border-t border-border p-3 lg:block">
              <InstallAppButton className="w-full" />
              {account}
            </div>
          )}
        </aside>

        <dialog
          ref={drawerRef}
          aria-label="Navigation menu"
          onCancel={event => { event.preventDefault(); setMobileDrawerOpen(false); }}
          onClose={() => setMobileDrawerOpen(false)}
          onClick={event => { if (event.target === event.currentTarget) setMobileDrawerOpen(false); }}
          className="jkr-mobile-drawer m-0 h-[100dvh] max-h-none w-[min(88vw,320px)] max-w-none overflow-hidden border-r border-border bg-surface p-0 text-foreground backdrop:bg-black/50"
        >
          <div className="flex h-full flex-col">
            <div className="flex shrink-0 items-center justify-between gap-2 border-b border-border p-4">
              <Link href="/app/dashboard" onClick={() => setMobileDrawerOpen(false)} className="flex min-w-0 items-center gap-2.5"><BrandMark /><span className="font-display text-lg font-semibold tracking-tight">JKR Calling</span></Link>
              <button type="button" onClick={() => setMobileDrawerOpen(false)} aria-label="Close navigation menu" className="flex h-11 w-11 items-center justify-center rounded-xl border border-border text-muted-foreground"><X className="h-5 w-5" /></button>
            </div>
            <NavLinks groups={navGroups} selected={selected} mobile onNavigate={() => setMobileDrawerOpen(false)} />
            <div className="shrink-0 space-y-3 border-t border-border p-4">
              {account}
              <InstallAppButton className="w-full" />
              <Button variant="outline" onClick={handleLogout} loading={loggingOut} className="w-full">Log out</Button>
            </div>
          </div>
        </dialog>

        <div className="min-w-0 flex-1">
          <header className="jkr-mobile-header sticky top-0 z-20 flex h-16 items-center justify-between gap-2 border-b border-border bg-surface/95 px-3 backdrop-blur-sm md:px-5">
            <div className="flex min-w-0 items-center gap-2">
              <button ref={menuRef} type="button" onClick={() => setMobileDrawerOpen(true)} aria-label="Open navigation menu" aria-expanded={mobileDrawerOpen} className="flex h-11 w-11 shrink-0 items-center justify-center rounded-xl border border-border text-muted-foreground hover:bg-surface-raised md:hidden"><Menu className="h-5 w-5" /></button>
              {pathname && pathname !== selected && pathname !== "/app" && selected && (
                <div className="hidden md:block"><BackButton fallbackHref={selected} showLabel={false} /></div>
              )}
              {activeWorkspace ? (
                <label className="flex min-w-0 items-center gap-1.5 rounded-xl bg-surface-raised px-2 py-1 md:px-3">
                  <span className="sr-only">Active workspace</span>
                  <select value={activeWorkspace.id} disabled={switching} className="min-h-9 min-w-0 max-w-[37vw] appearance-none bg-transparent text-sm font-semibold outline-none md:max-w-[200px]" onChange={event => handleSwitchWorkspace(event.target.value)}>
                    {workspaces.map(workspace => <option key={workspace.id} value={workspace.id} className="bg-surface">{workspace.name}</option>)}
                  </select>
                  <ChevronDown className="h-3.5 w-3.5 shrink-0 text-muted-foreground" />
                </label>
              ) : <span className="text-sm text-muted-foreground">No workspace</span>}
              {selectedLabel && <div className="hidden items-center gap-2 border-l border-border pl-3 text-sm text-muted-foreground xl:flex">{selectedLabel}</div>}
            </div>
            <div className="flex shrink-0 items-center gap-1.5 md:gap-3">
              <CommandPalette />
              <Link href="/app/billing" aria-label={coinDescription} title={coinDescription} className="flex min-h-10 min-w-0 max-w-[100px] items-center gap-1.5 rounded-xl border border-border px-2 text-sm font-semibold hover:bg-surface-raised md:max-w-none md:px-3">
                <Coins className="h-4 w-4 shrink-0 text-primary" />
                <span className="truncate tabular-nums">
                  {coinLabel}
                  {currentWallet?.balance != null && <span className="sm:hidden">s</span>}
                </span>
                {currentWallet?.balance != null && <span className="hidden text-xs font-normal text-muted-foreground sm:block">sec</span>}
              </Link>
              <ThemeToggle className="!h-10 !w-10 !rounded-xl" />
              <StartTourButton pageId={getTourPageId(pathname)} size="sm" variant="outline" label="Guide" className="hidden lg:inline-flex" />
              <Button variant="outline" onClick={handleLogout} loading={loggingOut} size="sm" className="hidden md:inline-flex">Log out</Button>
            </div>
          </header>
          <PendingInvitationsBanner />
          <main id="app-main" tabIndex={-1} className="jkr-app-main min-w-0 overflow-x-auto pb-20 outline-none md:pb-8">{children}</main>
          <FaqChatbox />
          <GuidedTourPlayer />
        </div>

        <nav aria-label="Mobile navigation" className="jkr-mobile-nav fixed inset-x-0 bottom-0 z-40 flex items-center justify-around border-t border-border bg-surface px-2 py-1.5 md:hidden">
          {MOBILE_NAV_TABS.map(tab => {
            const active = selectedMobile === tab.href;
            const Icon = tab.icon;
            return (
              <Link key={tab.href} href={tab.href as never} aria-current={active ? "page" : undefined} className={`flex min-h-12 min-w-0 flex-1 flex-col items-center justify-center gap-0.5 rounded-xl px-0.5 text-[11px] font-medium ${active ? "text-foreground font-semibold" : "text-muted-foreground"}`}>
                <span className={`flex h-7 w-12 items-center justify-center rounded-full ${active ? "bg-primary/20 text-foreground" : ""}`}>
                  <Icon className={`h-5 w-5 ${active ? "text-primary" : ""}`} />
                </span>
                <span className="truncate">{tab.label}</span>
              </Link>
            );
          })}
        </nav>
      </div>
    </GuidedTourProvider>
  );
}

function getTourPageId(pathname: string | null): string {
  if (pathname?.includes("/calls/live")) return "live_console";
  if (pathname?.includes("/campaigns")) return "campaigns";
  if (pathname?.includes("/calls")) return "calls";
  if (pathname?.includes("/analytics")) return "analytics";
  return "dashboard";
}
