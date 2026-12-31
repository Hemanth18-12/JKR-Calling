"use client";

import {
  CONSENT_PURPOSE_OPTIONS,
  CONSENT_SOURCE_OPTIONS,
  ContactCreate,
  LEAD_STAGES,
  SUPPRESSION_REASON_OPTIONS,
  SuppressionCreate,
  type ContactOut,
  type SuppressionOut,
} from "@jkr/contracts";
import { ApiClientError, contactsApi } from "@jkr/sdk";
import {
  Badge,
  Button,
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
  FieldError,
  Input,
  Label,
  useToast,
} from "@jkr/ui";
import { zodResolver } from "@hookform/resolvers/zod";
import { Download, ShieldOff, UserPlus } from "lucide-react";
import { useRouter } from "next/navigation";
import * as React from "react";
import { useForm } from "react-hook-form";

import { ContactProfilePanel } from "./contact-profile";

function ContactImportForm({ workspaceId }: { workspaceId: string }) {
  const router = useRouter();
  const [busy, setBusy] = React.useState(false);
  const [message, setMessage] = React.useState("");
  const upload = async (e: React.FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    const form = e.currentTarget;
    const data = new FormData(form);
    const file = data.get("file");
    if (!(file instanceof File) || !file.size || file.size > 100000) {
      setMessage("Choose a UTF-8 CSV file up to 100 KB.");
      return;
    }
    setBusy(true);
    setMessage("");
    try {
      const result = await contactsApi.importCsv(workspaceId, await file.text(), data.get("authorized") === "on");
      setMessage(`Added ${result.added}. Skipped ${result.duplicates} duplicates. No consent was granted.`);
      form.reset();
      router.refresh();
    } catch (err) {
      setMessage(err instanceof ApiClientError ? err.message : "Import failed. Check the file and try again.");
    } finally {
      setBusy(false);
    }
  };
  return <details className="min-w-0 rounded-xl border border-border bg-surface p-4 text-sm">
    <summary className="cursor-pointer font-semibold">Import contacts from CSV</summary>
    <form onSubmit={upload} className="mt-3 space-y-3">
      <p>Up to 200 contacts. Begin with <code>full_name,phone</code>. Optional columns are <code>preferred_language</code> and <code>lead_source</code>.</p>
      <p>Existing numbers are skipped. Importing grants no calling or messaging permission.</p>
      <input name="file" aria-label="Contacts CSV" className="w-full" type="file" accept=".csv,text/csv" required />
      <label className="block"><input name="authorized" type="checkbox" required /> I am authorized to add these contacts.</label>
      <Button size="sm" type="submit" loading={busy}>Import CSV</Button>
      <p role="status">{message}</p>
    </form>
  </details>;
}

function NewContactForm({ workspaceId }: { workspaceId: string }) {
  const router = useRouter();
  const [formError, setFormError] = React.useState<string | null>(null);
  const {
    register,
    handleSubmit,
    reset,
    formState: { errors, isSubmitting },
  } = useForm<ContactCreate>({ resolver: zodResolver(ContactCreate) });

  const onSubmit = async (data: ContactCreate) => {
    setFormError(null);
    try {
      await contactsApi.create(workspaceId, data);
      reset();
      router.refresh();
    } catch (err) {
      setFormError(err instanceof ApiClientError ? err.message : "Could not add contact.");
    }
  };

  return (
    <Card>
      <CardHeader>
        <CardTitle>Add contact</CardTitle>
        <CardDescription>Phone is normalized to E.164 and masked everywhere except unmasked-view.</CardDescription>
      </CardHeader>
      <CardContent>
        <form onSubmit={handleSubmit(onSubmit)} className="space-y-4">
          <div>
            <Label htmlFor="contact-name">Full name</Label>
            <Input id="contact-name" placeholder="Ravi Kumar" {...register("full_name")} />
            <FieldError>{errors.full_name?.message}</FieldError>
          </div>
          <div>
            <Label htmlFor="contact-phone">Phone</Label>
            <Input id="contact-phone" placeholder="9876543210" {...register("phone")} />
            <FieldError>{errors.phone?.message}</FieldError>
          </div>
          <div>
            <Label htmlFor="contact-source">Lead source</Label>
            <Input id="contact-source" placeholder="website_form" {...register("lead_source")} />
          </div>
          {formError ? <p className="text-sm text-danger">{formError}</p> : null}
          <Button type="submit" className="w-full" loading={isSubmitting}>
            <UserPlus className="h-4 w-4" /> Add contact
          </Button>
        </form>
      </CardContent>
    </Card>
  );
}

function SuppressForm({ workspaceId }: { workspaceId: string }) {
  const router = useRouter();
  const { toast } = useToast();
  const [formError, setFormError] = React.useState<string | null>(null);
  const {
    register,
    handleSubmit,
    reset,
    formState: { errors, isSubmitting },
  } = useForm<SuppressionCreate>({ resolver: zodResolver(SuppressionCreate), defaultValues: { reason: "customer_opt_out" } });

  const onSubmit = async (data: SuppressionCreate) => {
    setFormError(null);
    try {
      await contactsApi.suppress(workspaceId, data);
      toast({ title: "Number suppressed", description: "Takes effect immediately. No campaign can call it.", variant: "success" });
      reset({ reason: "customer_opt_out" });
      router.refresh();
    } catch (err) {
      setFormError(err instanceof ApiClientError ? err.message : "Could not suppress number.");
    }
  };

  return (
    <Card>
      <CardHeader>
        <CardTitle>Suppress a number</CardTitle>
        <CardDescription>Blocks every campaign, immediately and permanently until removed.</CardDescription>
      </CardHeader>
      <CardContent>
        <form onSubmit={handleSubmit(onSubmit)} className="space-y-4">
          <div>
            <Label htmlFor="suppress-phone">Phone</Label>
            <Input id="suppress-phone" placeholder="9876543210" {...register("phone")} />
            <FieldError>{errors.phone?.message}</FieldError>
          </div>
          <div>
            <Label htmlFor="suppress-reason">Reason</Label>
            <select id="suppress-reason" className="flex h-10 w-full rounded-md border border-border bg-surface px-3 py-2 text-sm" {...register("reason")}>
              {SUPPRESSION_REASON_OPTIONS.map((o) => (
                <option key={o.value} value={o.value}>{o.label}</option>
              ))}
            </select>
          </div>
          {formError ? <p className="text-sm text-danger">{formError}</p> : null}
          <Button type="submit" variant="destructive" className="w-full" loading={isSubmitting}>
            <ShieldOff className="h-4 w-4" /> Suppress
          </Button>
        </form>
      </CardContent>
    </Card>
  );
}

function ConsentRow({ workspaceId, contact }: { workspaceId: string; contact: ContactOut }) {
  const router = useRouter();
  const { toast } = useToast();
  const [showProfile, setShowProfile] = React.useState(false);
  const [open, setOpen] = React.useState(false);
  const [purpose, setPurpose] = React.useState("marketing");
  const [source, setSource] = React.useState("verbal_recorded");
  const [busy, setBusy] = React.useState(false);

  const submit = async () => {
    setBusy(true);
    try {
      await contactsApi.recordConsent(workspaceId, contact.id, { purpose: purpose as never, source: source as never });
      toast({ title: "Consent recorded", variant: "success" });
      setOpen(false);
      setShowProfile(false);
      router.refresh();
    } catch (err) {
      toast({ title: "Could not record consent", description: err instanceof ApiClientError ? err.message : undefined, variant: "danger" });
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="border-b border-border py-3 last:border-0">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="min-w-0 break-words">
          <p className="text-sm font-medium">{contact.full_name}</p>
          <p className="text-xs text-muted-foreground">{contact.phone_masked}{contact.lead_source ? ` · ${contact.lead_source}` : ""}</p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <span className="text-xs">{(contact.conversion_status || "new").replaceAll("_", " ")}</span>
          <Button size="sm" variant="secondary" aria-expanded={showProfile} onClick={()=>setShowProfile(o=>!o)}>{showProfile ? "Close profile" : "Profile"}</Button>
          {contact.is_suppressed ? <Badge variant="danger">suppressed</Badge> : null}
          <Badge variant={contact.consent_status === "granted" ? "success" : "secondary"}>{contact.consent_status}</Badge>
          <Button size="sm" variant="outline" onClick={() => setOpen((o) => !o)}>
            Record consent
          </Button>
        </div>
      </div>
      {showProfile && <ContactProfilePanel workspaceId={workspaceId} contact={contact}/>}
      {open ? (
        <div className="mt-3 flex flex-wrap items-end gap-2 rounded-md border border-border bg-surface-raised p-3">
          <div>
            <Label htmlFor={`purpose-${contact.id}`}>Purpose</Label>
            <select id={`purpose-${contact.id}`} className="flex h-9 rounded-md border border-border bg-surface px-2 text-sm" value={purpose} onChange={(e) => setPurpose(e.target.value)}>
              {CONSENT_PURPOSE_OPTIONS.map((o) => (
                <option key={o.value} value={o.value}>{o.label}</option>
              ))}
            </select>
          </div>
          <div>
            <Label htmlFor={`source-${contact.id}`}>Source</Label>
            <select id={`source-${contact.id}`} className="flex h-9 rounded-md border border-border bg-surface px-2 text-sm" value={source} onChange={(e) => setSource(e.target.value)}>
              {CONSENT_SOURCE_OPTIONS.map((o) => (
                <option key={o.value} value={o.value}>{o.label}</option>
              ))}
            </select>
          </div>
          <Button size="sm" onClick={submit} loading={busy}>
            Save
          </Button>
        </div>
      ) : null}
    </div>
  );
}

export function ContactsPage({
  workspaceId,
  contacts,
  suppressionEntries,
}: {
  workspaceId: string;
  contacts: ContactOut[];
  suppressionEntries: SuppressionOut[];
}) {
  const { toast } = useToast();

  const [search,setSearch] = React.useState("");
  const [filter,setFilter] = React.useState("");
  const [sort,setSort] = React.useState("latest");
  const shown = contacts.filter(c =>
    (!filter || (filter==="suppressed" ? c.is_suppressed : !c.is_suppressed && (c.conversion_status || "new")===filter))
    && [c.full_name,c.phone_masked,c.lead_source,c.email,c.preferred_language].some(v=>v?.toLowerCase().includes(search.trim().toLowerCase()))
  );
  if(sort==="name") shown.sort((a,b)=>a.full_name.localeCompare(b.full_name));
  if(sort==="last") shown.sort((a,b)=>(Date.parse(b.last_call_at || "")||0)-(Date.parse(a.last_call_at || "")||0));
  const exportContactsCsv = () => {
    if (shown.length === 0) {
      toast({ title: "No contacts to export", variant: "danger" });
      return;
    }
    const headers = [
      "Contact ID",
      "Full Name",
      "Phone (Masked)",
      "Email",
      "Lead Source",
      "Preferred Language",
      "Location",
      "Consent Status",
      "Suppressed",
      "Created At",
    ];
    const rows = shown.map(c => [
      c.id, c.full_name, c.phone_masked, c.email, c.lead_source, c.preferred_language, c.location,
      c.consent_status, c.is_suppressed ? "Yes" : "No", c.created_at
    ].map(value => {
      const text = value ?? "";
      const safe = /^\s*[=+\-@\t\r]/.test(text) ? "'" + text : text;
      return '"' + safe.replaceAll('"','""') + '"';
    }).join(","));

    const csvContent = [headers.join(","), ...rows].join("\r\n");
    const blob = new Blob([csvContent], { type: "text/csv;charset=utf-8" });
    const url = URL.createObjectURL(blob);
    const link = document.createElement("a");
    link.href = url;
    link.download = `contacts_leads_export_${new Date().toISOString().split("T")[0]}.csv`;
    document.body.appendChild(link);
    link.click();
    document.body.removeChild(link);
    URL.revokeObjectURL(url);
    toast({ title: "CSV Exported", description: `Exported ${shown.length} contact(s) to CSV.`, variant: "success" });
  };

  return (
    <div className="grid gap-6 lg:grid-cols-3">
      <Card className="min-w-0 lg:col-span-2">
        <CardHeader className="flex flex-row flex-wrap items-center justify-between gap-2">
          <div>
            <CardTitle>Contacts & Leads</CardTitle>
            <CardDescription>{contacts.length} contact{contacts.length === 1 ? "" : "s"}. Consent gates every campaign dispatch.</CardDescription>
          </div>
          <Button size="sm" variant="outline" className="text-xs h-8" onClick={exportContactsCsv}>
            <Download className="h-3.5 w-3.5 mr-1" /> Export CSV
          </Button>
        </CardHeader>
        <CardContent>
          <div className="grid gap-2 sm:grid-cols-3">
            <Input aria-label="Search contacts" placeholder="Search name or source" type="search" value={search} onChange={e=>setSearch(e.target.value)}/>
            <select className="h-10 min-w-0 rounded-md border border-border bg-surface px-2 text-sm" aria-label="Lead stage filter" value={filter} onChange={e=>setFilter(e.target.value)}>
              <option value="">All stages</option>
              {LEAD_STAGES.map(stage=><option key={stage} value={stage}>{stage.replaceAll("_"," ")}</option>)}
              <option value="suppressed">Do not contact</option>
            </select>
            <select className="h-10 min-w-0 rounded-md border border-border bg-surface px-2 text-sm" aria-label="Sort contacts" value={sort} onChange={e=>setSort(e.target.value)}>
              <option value="latest">Newest</option><option value="name">Name</option><option value="last">Last call</option>
            </select>
          </div>
          <p role="status" className="mt-3 text-xs text-muted-foreground">{shown.length} shown · CSV includes these contacts with masked numbers</p>
          {contacts.length === 0 ? (
            <p className="text-sm text-muted-foreground">No contacts yet: add your first one.</p>
          ) : shown.length === 0 ? (
            <p className="py-4 text-sm text-muted-foreground">No contacts match your current search or filter.</p>
          ) : (
            shown.map((c) => <ConsentRow key={workspaceId+c.id} workspaceId={workspaceId} contact={c} />)
          )}
        </CardContent>
      </Card>
      <div className="min-w-0 space-y-6">
        <NewContactForm workspaceId={workspaceId} />
        <ContactImportForm workspaceId={workspaceId} />
        <SuppressForm workspaceId={workspaceId} />
        {suppressionEntries.length > 0 ? (
          <Card>
            <CardHeader>
              <CardTitle>Suppression list</CardTitle>
              <CardDescription>{suppressionEntries.length} number{suppressionEntries.length === 1 ? "" : "s"} blocked.</CardDescription>
            </CardHeader>
            <CardContent className="space-y-2">
              {suppressionEntries.map((s) => (
                <div key={s.id} className="flex items-center justify-between text-sm">
                  <span>{s.phone_masked}</span>
                  <Badge variant="danger">{s.reason.replace(/_/g, " ")}</Badge>
                </div>
              ))}
            </CardContent>
          </Card>
        ) : null}
      </div>
    </div>
  );
}
