import type { MetadataRoute } from "next";

export default function manifest(): MetadataRoute.Manifest {
  return {
    id: "/",
    name: "JKR AI Calling",
    short_name: "JKR Calling",
    description: "Business voice assistants, calls, appointments and customer follow-ups.",
    start_url: "/app/dashboard",
    scope: "/",
    display: "standalone",
    background_color: "#06080d",
    theme_color: "#06080d",
    lang: "en",
    icons: [
      { src: "/icons/jkr-192.png", sizes: "192x192", type: "image/png", purpose: "any" },
      { src: "/icons/jkr-512.png", sizes: "512x512", type: "image/png", purpose: "any" },
      { src: "/icons/jkr-maskable-512.png", sizes: "512x512", type: "image/png", purpose: "maskable" },
    ],
  };
}
