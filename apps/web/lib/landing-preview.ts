export const PREVIEW_SAMPLES = {
  telugu: {
    label: "Telugu + EN",
    locale: "te-IN",
    assistant: "హాయ్ అండి! నేను JKR AI అసిస్టెంట్‌ని. మీకు మా products గురించి ఏమైనా doubts ఉన్నాయా?",
    customer: "అవునండి, కొత్త collection ఎప్పుడు వస్తుంది?",
    reply: "కొత్త collection శుక్రవారం వస్తుందండి. మీకు ఏ రంగు కావాలి?",
  },
  pureTelugu: {
    label: "తెలుగు",
    locale: "te-IN",
    assistant: "నమస్కారం అండి! నేను JKR AI సహాయకుడిని. మీకు ఏమైనా సందేహాలున్నాయా?",
    customer: "కొత్త బట్టలు ఎప్పుడు వస్తాయండి?",
    reply: "శుక్రవారం వస్తాయండి. మీకు ఏ రంగు కావాలి?",
  },
  hindi: {
    label: "हिन्दी",
    locale: "hi-IN",
    assistant: "नमस्ते! मैं JKR का AI सहायक हूँ। क्या आप हमारे कपड़ों के बारे में कुछ पूछना चाहेंगे?",
    customer: "नए कपड़े कब आएँगे?",
    reply: "शुक्रवार को आएँगे। आपको कौन सा रंग पसंद है?",
  },
  mixedHindi: {
    label: "Hindi + EN",
    locale: "hi-IN",
    assistant: "नमस्ते! मैं JKR का AI assistant हूँ। क्या आप हमारे products के बारे में कुछ पूछना चाहेंगे?",
    customer: "नया collection कब आएगा?",
    reply: "नया collection शुक्रवार को आएगा। आपको कौन सा colour चाहिए?",
  },
  english: {
    label: "English",
    locale: "en-IN",
    assistant: "Hi! I’m the JKR AI assistant. Can I help you find something in our collection?",
    customer: "When will the new collection arrive?",
    reply: "It arrives on Friday. Is there a particular colour you’re looking for?",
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
