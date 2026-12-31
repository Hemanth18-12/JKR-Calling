"use client";

import type { AgentDetail, AgentVersionDetail } from "@jkr/contracts";
import { agentsApi } from "@jkr/sdk";
import {
  Button,
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
  Input,
} from "@jkr/ui";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState, type FormEvent } from "react";

const categories: Record<string, string[]> = {
  "Hospital or clinic": [
    "Departments",
    "Doctors",
    "Doctor availability",
    "Packages",
    "Appointment duration",
    "Cancellation policy",
    "Emergency contact",
  ],
  "Retail or clothing": [
    "Collections",
    "Brands",
    "Sizes",
    "Colours",
    "Stock",
    "Returns",
    "Delivery",
  ],
  Education: [
    "Courses",
    "Eligibility",
    "Scholarships",
    "Admission deadlines",
    "Hostel",
    "Visiting hours",
    "Counselling",
  ],
  "Real estate": ["Project", "Units", "Amenities", "Site visits"],
  "Online seller": [
    "Features",
    "Variants",
    "Stock",
    "Warranty",
    "Delivery charges",
    "Delivery",
    "Returns",
    "Payment information",
  ],
  "Home services": [
    "Service areas",
    "Availability",
    "Duration",
    "Booking conditions",
  ],
  "Hotels and restaurants": [
    "Menu",
    "Reservations",
    "Availability",
    "Cancellation policy",
  ],
  Other: ["Policies", "FAQs"],
};
const models = {
  physical: "Physical store",
  clinic: "Hospital or clinic",
  online: "Online only",
  home: "Home services",
  multiple: "Multiple branches",
  hybrid: "Hybrid",
  custom: "Custom",
};
const objectives: Record<string, string> = {
  qualify_and_route: "Answer enquiries and arrange callbacks",
  qualify_lead: "Introduce products or services and qualify leads",
  book_appointment: "Offer an appointment",
  renewal_reminder: "Remind customers about renewal",
  collect_feedback: "Collect customer feedback",
};
const details = {
  description: "Public business description",
  phone: "Business phone",
  email: "Business email",
  website: "Website (HTTPS)",
  channels: "Preferred contact channels",
  hours: "Operating hours",
  timezone: "Time zone",
  services: "Products and services",
  prices: "Approved prices and fees",
  offer: "Current offer",
  offer_expires: "Offer valid through",
};
const location = {
  name: "Branch name",
  address: "Full postal address",
  landmark: "Landmark",
  maps_url: "Google Maps share link",
  building: "Building",
  street: "Street",
  area: "Area",
  city: "City",
  state: "State",
  postal_code: "Postal code",
  latitude: "Latitude",
  longitude: "Longitude",
  hours: "Branch hours",
  phone: "Branch phone",
  access: "Parking and access",
  services: "Branch services",
};
const types: Record<string, string> = {
  email: "email",
  website: "url",
  maps_url: "url",
  offer_expires: "date",
  phone: "tel",
  latitude: "number",
  longitude: "number",
};
const grid = "grid gap-4 sm:grid-cols-2";
const select =
  "block mt-1 w-full min-w-0 rounded-lg border border-border bg-surface p-2.5 text-sm";
type Values = Record<string, string>;
type Profile = Partial<Record<keyof typeof details, string>> & {
  category: string;
  business_type: string;
  facts: Values;
  branches: Values[];
};

function field(
  key: string,
  label: string,
  value: string,
  change: (v: string) => void,
  required = false,
) {
  const coordinate = types[key] === "number";
  const limit = key === "latitude" ? 90 : 180;
  const short = [
    "phone",
    "email",
    "channels",
    "timezone",
    "name",
    "landmark",
    "building",
    "street",
    "area",
    "city",
    "state",
    "postal_code",
  ].includes(key);
  return (
    <label key={key} className="min-w-0 text-sm">
      {label}
      {required && " *"}
      <Input
        className="mt-1"
        value={value}
        required={required}
        type={types[key] ?? "text"}
        step={coordinate ? "any" : undefined}
        min={coordinate ? -limit : undefined}
        max={coordinate ? limit : undefined}
        pattern={
          key === "phone" ? "\\+?[0-9][0-9 \\(\\)\\-]{5,21}[0-9]" : undefined
        }
        maxLength={short ? 120 : 500}
        onChange={(e) => change(e.target.value)}
      />
    </label>
  );
}

export function BusinessEditor({
  agent,
  workspaceId,
  workspaceTimezone,
  wallet,
  version,
}: {
  agent: AgentDetail;
  workspaceId: string;
  workspaceTimezone: string;
  wallet: {
    available_seconds: number;
    trial_seconds_remaining: number;
    reserved_seconds: number;
  } | null;
  version: AgentVersionDetail;
}) {
  const router = useRouter();
  const base = `/app/agents/${agent.id}`;
  const locked = version.status === "published";
  const [profile, setProfile] = useState<Profile>(
    () =>
      (version.escalation_policy.business_profile as Profile | undefined) ?? {
        category: "Other",
        business_type: "physical",
        timezone: workspaceTimezone || "Asia/Kolkata",
        facts: {},
        branches: [],
      },
  );
  const [objective, setObjective] = useState(version.primary_objective);
  const [pending, setPending] = useState(false);
  const [error, setError] = useState("");
  const [saved, setSaved] = useState(false);
  const change = (data: Partial<Profile>) => {
    setProfile((current) => ({ ...current, ...data }));
    setError("");
    setSaved(false);
  };
  const branches = profile.branches;
  const missing = ["services", "prices", "hours", "phone"].filter(
    (key) => !profile[key as keyof Profile],
  );
  const save = async (e: FormEvent) => {
    e.preventDefault();
    if (locked || pending) return;
    if (
      new Set(branches.map((b) => b.name?.trim().toLowerCase())).size !==
      branches.length
    )
      return setError("Give each branch a different name.");
    if (
      branches.some(
        (b) =>
          (String(b.latitude ?? "") === "") !==
          (String(b.longitude ?? "") === ""),
      )
    )
      return setError("Enter both coordinates or leave both blank.");
    if (branches.length && profile.business_type === "online")
      return setError(
        "Remove the listed locations before switching to online only.",
      );
    if (
      branches.some(
        (b) =>
          b.maps_url &&
          !/^https:\/\/(maps\.app\.goo\.gl\/|(?:www\.)?google\.com\/maps(?:\/|\?|$)|maps\.google\.com\/)/i.test(
            b.maps_url,
          ),
      )
    )
      return setError("Use a Google Maps share link for each location.");
    try {
      Intl.DateTimeFormat("en", { timeZone: profile.timezone });
    } catch {
      return setError("Enter a valid time zone such as Asia/Kolkata.");
    }
    setPending(true);
    setError("");
    try {
      const business_profile = {
        ...profile,
        facts: Object.fromEntries(
          Object.entries(profile.facts).filter(([, v]) => v.trim()),
        ),
        branches: branches.map((b) =>
          Object.fromEntries(
            Object.entries(b)
              .map(([k, v]) => [k, typeof v === "string" ? v.trim() : v] as const)
              .filter(([, v]) => v !== ""),
          ),
        ),
      };
      await agentsApi.updateVersion(workspaceId, agent.id, version.id, {
        primary_objective: objective,
        escalation_policy: { ...version.escalation_policy, business_profile },
      });
      setSaved(true);
      router.refresh();
    } catch {
      setError(
        "Could not save. Check the contact details, HTTPS links and public branch information, then retry.",
      );
    } finally {
      setPending(false);
    }
  };
  const clone = async () => {
    setPending(true);
    try {
      const draft = await agentsApi.createVersion(
        workspaceId,
        agent.id,
        version.id,
      );
      router.push(`${base}/business?version=${draft.id}` as never);
      router.refresh();
    } catch {
      setError("Could not create a draft. Try again.");
      setPending(false);
    }
  };
  return (
    <form className="max-w-4xl space-y-5" onSubmit={save}>
      <Card>
        <CardHeader>
          <CardTitle className="break-words">
            {agent.business_identity} · v{version.version_number}
          </CardTitle>
          <CardDescription>
            Business profile · {agent.primary_language}. Add only approved
            public facts. Keep customer details, credentials and private records
            out of this form.
          </CardDescription>
          {locked && (
            <Button
              type="button"
              variant="secondary"
              className="self-start"
              loading={pending}
              onClick={clone}
            >
              Create draft to edit
            </Button>
          )}
        </CardHeader>
        <CardContent>
          <fieldset className="min-w-0 space-y-5" disabled={locked || pending}>
            <legend className="font-semibold">1. Business details</legend>
            <div className={grid}>
              <label className="min-w-0 text-sm">
                Category
                <select
                  className={select}
                  value={profile.category}
                  onChange={(e) => change({ category: e.target.value })}
                >
                  {Object.keys(categories).map((key) => (
                    <option key={key}>{key}</option>
                  ))}
                </select>
              </label>
              <label className="min-w-0 text-sm">
                How you operate
                <select
                  className={select}
                  value={profile.business_type}
                  onChange={(e) => change({ business_type: e.target.value })}
                >
                  {Object.entries(models).map(([key, label]) => (
                    <option value={key} key={key}>
                      {label}
                    </option>
                  ))}
                </select>
              </label>
              {Object.entries(details).map(([key, label]) =>
                field(
                  key,
                  label,
                  profile[key as keyof typeof details] ?? "",
                  (value) => change({ [key]: value }),
                  key === "timezone" ||
                    (key === "offer" && !!profile.offer_expires) ||
                    (key === "offer_expires" && !!profile.offer),
                ),
              )}
            </div>
            <h2 className="font-semibold">2. {profile.category} information</h2>
            <p className="text-sm text-muted-foreground">
              Use the offer field above for time-limited discounts. Upload
              optional supporting documents in Knowledge. Publish to use these facts on new calls.
            </p>
            <div className={grid}>
              {[
                ...new Set([
                  ...(categories[profile.category] ?? []),
                  "FAQs", "Policies",
                  ...Object.keys(profile.facts),
                ]),
              ].map((key) =>
                field(key, key, profile.facts[key] ?? "", (value) =>
                  change({ facts: { ...profile.facts, [key]: value } }),
                ),
              )}
            </div>
            {(profile.business_type !== "online" || branches.length > 0) && (
              <>
                <h2 className="font-semibold">Public locations</h2>
                <p className="text-sm text-muted-foreground">
                  Optional. Open every map link yourself and verify the pin
                  before publishing.
                </p>
                {branches.map((branch, i) => (
                  <fieldset
                    key={i}
                    className="min-w-0 space-y-3 rounded-xl border border-border p-4"
                  >
                    <legend className="px-2 text-sm font-semibold">
                      Branch {i + 1}
                    </legend>
                    <div className={grid}>
                      {Object.entries(location).map(([key, label]) =>
                        field(
                          key,
                          label,
                          branch[key] ?? "",
                          (value) =>
                            change({
                              branches: branches.map((b, j) =>
                                i === j ? { ...b, [key]: value } : b,
                              ),
                            }),
                          key === "name" || key === "address",
                        ),
                      )}
                    </div>
                    <Button
                      type="button"
                      variant="secondary"
                      onClick={() =>
                        change({ branches: branches.filter((_, j) => i !== j) })
                      }
                    >
                      Remove branch {i + 1}
                    </Button>
                  </fieldset>
                ))}
                {branches.length < 20 && profile.business_type !== "online" && (
                  <Button
                    type="button"
                    variant="secondary"
                    onClick={() => change({ branches: [...branches, {}] })}
                  >
                    Add branch
                  </Button>
                )}
              </>
            )}
            <h2 className="font-semibold">3. Review the call</h2>
            <label className="block text-sm">
              Call objective
              <select
                className={select}
                value={objective}
                onChange={(e) => {
                  setObjective(e.target.value);
                  setSaved(false);
                }}
              >
                {!objectives[objective] && (
                  <option value={objective}>{objective}</option>
                )}
                {Object.entries(objectives).map(([key, label]) => (
                  <option value={key} key={key}>
                    {label}
                  </option>
                ))}
              </select>
            </label>
            <div className="space-y-2 break-words rounded-xl bg-surface-raised p-4 text-sm">
              <p>
                {profile.category} · {branches.length} public locations ·{" "}
                {profile.timezone}
              </p>
              <p>
                {missing.length
                  ? "Optional details missing — " + missing.join(", ")
                  : "Services, prices, hours and phone provided."}
              </p>
              <p>
                Appointments use {workspaceTimezone}. The business time zone
                controls offer expiry.
              </p>
              <p>
                One connected minute costs 60 coins before trial credit.{" "}
                {!wallet
                  ? "Wallet unavailable."
                  : wallet.reserved_seconds
                    ? "Another call has reserved your balance."
                    : wallet.available_seconds < 60
                      ? `Only ${wallet.available_seconds} seconds available.`
                      : `Estimated debit now — ${Math.min(wallet.trial_seconds_remaining, 60)} trial seconds and ${Math.max(0, 60 - wallet.trial_seconds_remaining)} coins.`}{" "}
                <Link href="/app/billing" className="text-primary underline">
                  Wallet
                </Link>
              </p>
              <p>Saved greeting script (live openings may vary by objective)</p>
              <blockquote>{version.greeting_text}</blockquote>
            </div>
            {!locked && (
              <Button type="submit" loading={pending}>
                Save draft
              </Button>
            )}
          </fieldset>
          {error && (
            <p role="alert" className="mt-3 text-sm text-danger">
              {error}
            </p>
          )}
          {saved && (
            <p role="status" className="mt-3 text-sm">
              Draft saved. Test a question and review your settings before
              publishing.
            </p>
          )}
        </CardContent>
      </Card>
      <nav
        className="flex flex-wrap gap-4 text-sm text-primary"
        aria-label="Next setup steps"
      >
        {[
          ["knowledge", "Add knowledge"],
          ["persona", "Review greeting"],
          ["voice", "Choose voice"],
          ["tools", "Check tools"],
          ["test", "Test conversation"],
          ["", "Review and publish"],
        ].map(([segment, label]) => (
          <Link
            className="underline"
            key={label}
            href={`${base}${segment ? "/" + segment : ""}` as never}
          >
            {label}
          </Link>
        ))}
      </nav>
    </form>
  );
}
