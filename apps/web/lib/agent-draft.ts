/** Starter suggestions only: never invent the caller's business identity. */
export const AGENT_DRAFT_KEY = "jkr.agent-setup-draft.v1";

export function suggestAgentStarter(prompt = "", category?: string) {
  const text = prompt.toLowerCase();
  let template = "warm_receptionist";
  let name = "Customer Support Assistant";
  if (
    category === "appointments" ||
    (!category && /appointment|dental|clinic|doctor|book a slot/.test(text))
  ) {
    template = "appointment_coordinator";
    name = "Appointment Coordinator";
  } else if (
    category === "lead_qualification" ||
    (!category && /sales|real estate|property|lead|buyer/.test(text))
  ) {
    template = "sales_qualifier";
    name = "Sales Assistant";
  } else if (
    category === "collections" ||
    (!category && /emi|payment|collection|reminder/.test(text))
  ) {
    template = "retention_specialist";
    name = "Payment Reminder Assistant";
  } else if (category === "feedback") {
    name = "Customer Feedback Assistant";
  }
  let language = "te-en-IN";
  const telugu = /telugu|తెలుగు/.test(text);
  const hindi = /hindi|हिंदी|हिन्दी/.test(text);
  const english = /english/.test(text);
  if (hindi && !telugu) language = english ? "hi-en-IN" : "hi-IN";
  else if (telugu) language = english ? "te-en-IN" : "te-IN";
  else if (english) language = "en-IN";
  return { name, template, language };
}
