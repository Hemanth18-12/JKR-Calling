/** @type {import('next').NextConfig} */
const nextConfig = {
  reactStrictMode: true,
  transpilePackages: ["@jkr/ui", "@jkr/sdk", "@jkr/contracts"],
  eslint: {
    ignoreDuringBuilds: true,
  },
  experimental: {
    typedRoutes: true,
  },
  async headers() {
    return [{
      source: "/jkr-sw.js",
      headers: [
        { key: "Cache-Control", value: "no-cache, no-store, must-revalidate" },
        { key: "Service-Worker-Allowed", value: "/" },
      ],
    }];
  },
  async rewrites() {
    const apiUrl =
      process.env.API_BASE_URL ||
      process.env.NEXT_PUBLIC_API_BASE_URL ||
      process.env.NEXT_PUBLIC_API_URL ||
      (process.env.VERCEL ? "https://jkr-api.onrender.com" : "http://localhost:8000");
    const firebaseProject = process.env.NEXT_PUBLIC_FIREBASE_PROJECT_ID || "jkr-calling-d62f9";
    return [
      // Firebase redirect fallback on third-party hosting: configure authDomain
      // to the frontend hostname and authorize its OAuth redirect URI first.
      {
        source: "/__/auth/:path*",
        destination: `https://${firebaseProject}.firebaseapp.com/__/auth/:path*`,
      },
      {
        source: "/api/v1/:path*",
        destination: `${apiUrl.replace(/\/$/, "")}/api/v1/:path*`,
      },
    ];
  },
};

export default nextConfig;

