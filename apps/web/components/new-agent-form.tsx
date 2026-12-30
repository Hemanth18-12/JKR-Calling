"use client";

import { AgentCreate, LANGUAGE_OPTIONS, type PersonaTemplateOut } from "@jkr/contracts";
import { agentsApi, ApiClientError } from "@jkr/sdk";
import { Button, Card, CardContent, CardDescription, CardHeader, CardTitle, FieldError, Input, Label, Textarea } from "@jkr/ui";
import { zodResolver } from "@hookform/resolvers/zod";
import { ArrowLeft, Sparkles } from "lucide-react";
import { useRouter } from "next/navigation";
import Link from "next/link";
import { AGENT_DRAFT_KEY, suggestAgentStarter } from "@/lib/agent-draft";
import * as React from "react";
import { useForm } from "react-hook-form";

export function NewAgentForm({
  workspaceId,
  templates,
  initialPrompt,
  initialCategory,
}: {
  workspaceId: string;
  templates: PersonaTemplateOut[];
  initialPrompt?: string;
  initialCategory?: string;
}) {
  const router = useRouter();
  const [formError, setFormError] = React.useState<string | null>(null);

  const starter = suggestAgentStarter(initialPrompt, initialCategory);
  const templateFor = React.useCallback((key: string) => templates.some((t) => t.key === key) ? key : (templates[0]?.key || "warm_receptionist"), [templates]);
  const {
    register,
    handleSubmit,
    reset,
    formState: { errors, isSubmitting, isDirty },
  } = useForm<AgentCreate>({
    resolver: zodResolver(AgentCreate),
    defaultValues: {
      name: initialPrompt || initialCategory ? starter.name : "",
      business_identity: "",
      description: initialPrompt || "",
      primary_language: starter.language,
      persona_template: templateFor(starter.template),
    },
  });
  const [hasPrompt, setHasPrompt] = React.useState(Boolean(initialPrompt));
  const loadedDraft = React.useRef(false);
  React.useEffect(() => {
    if (loadedDraft.current) return;
    loadedDraft.current = true;
    try {
      const stored = sessionStorage.getItem(AGENT_DRAFT_KEY);
      sessionStorage.removeItem(AGENT_DRAFT_KEY);
      if (!stored || isDirty || initialPrompt) return;
      const draft = JSON.parse(stored) as { workspaceId?: string; prompt?: string; category?: string };
      if (draft.workspaceId !== workspaceId || typeof draft.prompt !== "string") return;
      const inferred = suggestAgentStarter(draft.prompt, draft.category);
      reset({ name: inferred.name, business_identity: "", description: draft.prompt.slice(0, 1200), primary_language: inferred.language, persona_template: templateFor(inferred.template) });
      setHasPrompt(true);
    } catch { /* Storage is optional; the manual form remains usable. */ }
  }, [workspaceId, initialPrompt, reset, isDirty, templateFor]);

  const onSubmit = async (data: AgentCreate) => {
    setFormError(null);
    if (!data.name.trim() || !data.business_identity.trim()) {
      setFormError("Enter a real assistant name and business name before creating your draft.");
      return;
    }
    try {
      const agent = await agentsApi.create(workspaceId, { ...data, name: data.name.trim(), business_identity: data.business_identity.trim() });
      router.push(`/app/agents/${agent.id}`);
    } catch (err) {
      setFormError(err instanceof ApiClientError ? err.message : "Could not create agent.");
    }
  };

  return (
    <div className="mx-auto max-w-3xl space-y-5">
      <Link href="/app/agents" className="inline-flex items-center gap-2 text-sm text-muted-foreground hover:text-primary"><ArrowLeft className="h-4 w-4" /> Back to assistants</Link>
      <Card className="border-border/80 bg-surface">
      <CardHeader>
        <CardTitle className="flex items-center gap-2">
          {hasPrompt && <Sparkles className="h-5 w-5 text-primary" />}
          <span>New Voice AI Assistant</span>
        </CardTitle>
        <CardDescription>
          {hasPrompt
            ? "Review the suggested starter template and language. Enter your real business name; no call will be placed."
            : "Create a draft with a template, then add business knowledge, review the voice and test it before publishing."}
        </CardDescription>
      </CardHeader>
      <CardContent>
        <form onSubmit={handleSubmit(onSubmit)} className="space-y-4">
          <div>
            <Label htmlFor="agent-name">Agent Name</Label>
            <Input id="agent-name" placeholder="Appointment Coordinator" {...register("name")} />
            <FieldError>{errors.name?.message}</FieldError>
          </div>
          <div>
            <Label htmlFor="business-identity">Business name (spoken in the greeting)</Label>
            <Input id="business-identity" placeholder="Your actual business name" {...register("business_identity")} />
            <FieldError>{errors.business_identity?.message}</FieldError>
          </div>
          <div>
            <Label htmlFor="persona-template">What should the assistant do?</Label>
            <select
              id="persona-template"
              className="flex h-10 w-full rounded-md border border-border bg-surface px-3 py-2 text-sm text-foreground focus-visible:outline-none focus-visible:ring-1 focus-visible:ring-primary"
              {...register("persona_template")}
            >
              {templates.map((t) => (
                <option key={t.key} value={t.key}>
                  {t.label}
                </option>
              ))}
            </select>
          </div>
          <div>
            <Label htmlFor="primary-language">Primary speaking language</Label>
            <select
              id="primary-language"
              className="flex h-10 w-full rounded-md border border-border bg-surface px-3 py-2 text-sm text-foreground focus-visible:outline-none focus-visible:ring-1 focus-visible:ring-primary"
              {...register("primary_language")}
            >
              {LANGUAGE_OPTIONS.map((l) => (
                <option key={l.value} value={l.value}>
                  {l.label}
                </option>
              ))}
            </select>
          </div>
          <div>
            <Label htmlFor="description">Business objective and instructions</Label>
            <Textarea
              id="description"
              rows={3}
              placeholder="What does your business offer? What should the assistant help callers with?"
              maxLength={1200}
              {...register("description")}
            />
          </div>
          {formError ? <p role="alert" className="text-sm text-danger">{formError}</p> : null}
          <Button type="submit" variant="default" className="w-full font-bold" loading={isSubmitting}>
            Create draft assistant
          </Button>
        </form>
      </CardContent>
    </Card>
      <div className="grid gap-2 rounded-xl border border-border/60 bg-surface p-4 text-sm sm:grid-cols-3"><span>1. Add knowledge and policies</span><span>2. Test chat and phone voice</span><span>3. Publish when ready</span></div>
    </div>
  );
}
