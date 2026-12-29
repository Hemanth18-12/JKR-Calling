import "@jkr/ui/styles.css";
import "./globals.css";

import type { Metadata, Viewport } from "next";
import localFont from "next/font/local";

import { Providers } from "./providers";
import { PwaProvider } from "@/components/pwa-provider";

const outfit = localFont({
  src: "../node_modules/@fontsource-variable/outfit/files/outfit-latin-wght-normal.woff2",
  weight: "100 900",
  variable: "--font-display",
  display: "swap",
});

const plusJakarta = localFont({
  src: "../node_modules/@fontsource-variable/plus-jakarta-sans/files/plus-jakarta-sans-latin-wght-normal.woff2",
  weight: "200 800",
  variable: "--font-sans",
  display: "swap",
});

const notoTelugu = localFont({
  src: "../node_modules/@fontsource-variable/noto-sans-telugu/files/noto-sans-telugu-telugu-wght-normal.woff2",
  weight: "100 900",
  variable: "--font-telugu",
  display: "swap",
});

const notoDevanagari = localFont({
  src: "../node_modules/@fontsource-variable/noto-sans-devanagari/files/noto-sans-devanagari-devanagari-wght-normal.woff2",
  weight: "100 900",
  variable: "--font-devanagari",
  display: "swap",
});

const jetBrainsMono = localFont({
  src: "../node_modules/@fontsource-variable/jetbrains-mono/files/jetbrains-mono-latin-wght-normal.woff2",
  weight: "100 800",
  variable: "--font-mono",
  display: "swap",
});

export const metadata: Metadata = {
  title: "JKR AI Calling | India-first AI Voice Platform",
  description:
    "Multilingual AI revenue agent platform for India. Makes and receives calls in Telugu, Hindi, and English. Qualifies leads, books appointments, and proves it worked.",
  keywords: ["AI calling", "multilingual", "Telugu", "Hindi", "India", "lead qualification"],
  manifest: "/manifest.webmanifest",
  icons: {
    icon: [{ url: "/icons/jkr-192.png", sizes: "192x192", type: "image/png" }],
    apple: [{ url: "/icons/jkr-apple-180.png", sizes: "180x180", type: "image/png" }],
  },
  appleWebApp: { capable: true, title: "JKR Calling", statusBarStyle: "black-translucent" },
};

export const viewport: Viewport = {
  width: "device-width",
  initialScale: 1,
  viewportFit: "cover",
  themeColor: "#06080d",
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html
      lang="en"
      data-theme="dark"
      className={`dark ${outfit.variable} ${plusJakarta.variable} ${notoTelugu.variable} ${notoDevanagari.variable} ${jetBrainsMono.variable}`}
      suppressHydrationWarning
    >
      <head>
        <script
          dangerouslySetInnerHTML={{
            __html: `(function(){try{var t=localStorage.getItem('jkr_theme');if(!t){t='dark';localStorage.setItem('jkr_theme','dark');}document.documentElement.setAttribute('data-theme',t);if(t==='dark'){document.documentElement.classList.add('dark');}else{document.documentElement.classList.remove('dark');}}catch(e){}})();`,
          }}
        />
      </head>
      <body className="min-h-screen bg-background font-sans text-foreground antialiased">
        <Providers><PwaProvider>{children}</PwaProvider></Providers>
      </body>
    </html>
  );
}
