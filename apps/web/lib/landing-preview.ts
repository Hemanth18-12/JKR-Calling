export const PREVIEW_SAMPLES = {
  telugu: {
    label: "Telugu + EN",
    locale: "te-IN",
    assistant: "హాయ్ అండి! నేను JKR AI అసిస్టెంట్‌ని. మీకు మా products గురించి ఏమైనా questions ఉన్నాయా?",
    customer: "అవునండి, కొత్త collection ఏమైనా ఉందా?",
  },
  hindi: {
    label: "Hindi",
    locale: "hi-IN",
    assistant: "नमस्ते! मैं JKR का AI असिस्टेंट हूँ। क्या आपको हमारी services के बारे में जानकारी चाहिए?",
    customer: "जी, मुझे नई सर्विस के बारे में बताइए।",
  },
  english: {
    label: "English",
    locale: "en-IN",
    assistant: "Hi! I’m the JKR AI assistant. Can I help you learn more about our products today?",
    customer: "Yes, please tell me what's available.",
  },
} as const;

export type PreviewLanguage = keyof typeof PREVIEW_SAMPLES;

// Do not fall back to a remote/cloud browser voice or a different language.
export function pickLocalVoice<T extends Pick<SpeechSynthesisVoice, "lang" | "localService">>(voices: readonly T[], locale: string): T | undefined {
  const lang = locale.toLowerCase();
  const prefix = lang.split("-")[0];
  return voices.find(v => v.localService && v.lang.toLowerCase() === lang)
    ?? voices.find(v => v.localService && v.lang.toLowerCase().split("-")[0] === prefix);
}
