const LANGUAGES = ["en-IN", "te-IN", "hi-IN"] as const;
export type NarrationLanguage = (typeof LANGUAGES)[number];

type TourScripts = Record<
  string,
  { steps: { narration: Record<NarrationLanguage, string> }[] }
>;

export function paidTourNarrationEnabled(
  env: Record<string, string | undefined>,
) {
  return (
    env.ENABLE_TOUR_PROVIDER_TTS === "true" &&
    Boolean(env.SARVAM_TOUR_TTS_API_KEY?.trim())
  );
}

export function approvedTourNarration(body: unknown, tours: TourScripts) {
  if (!body || typeof body !== "object") return null;
  const { text, language_code } = body as Record<string, unknown>;
  if (
    typeof text !== "string" ||
    !text ||
    text.length > 1200 ||
    typeof language_code !== "string"
  )
    return null;
  if (!LANGUAGES.includes(language_code as NarrationLanguage)) return null;
  const language = language_code as NarrationLanguage;
  const approved = Object.values(tours).some((t) =>
    t.steps.some((s) => s.narration[language] === text),
  );
  return approved ? { text, language } : null;
}
