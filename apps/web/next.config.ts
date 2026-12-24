import type { NextConfig } from "next";

// The browser only talks to this origin; /api/* is proxied to the FastAPI backend so the
// session cookie is first-party (SameSite=Lax). NEXT_PUBLIC_API_URL is the proxy target.
const API_TARGET = process.env.NEXT_PUBLIC_API_URL ?? "http://127.0.0.1:8000";

// Static demo host (no API): only the landing page and the sample viewer work.
const DEMO_ONLY = process.env.NEXT_PUBLIC_DEMO_ONLY === "1";

// DPDP needs a working grievance contact. A production build without one fails (the demo host is exempt).
if (process.env.NODE_ENV === "production" && !DEMO_ONLY && !process.env.NEXT_PUBLIC_CONTACT_EMAIL)
  throw new Error("NEXT_PUBLIC_CONTACT_EMAIL is required for a production build. Set it, or NEXT_PUBLIC_DEMO_ONLY=1 for the demo host.");

const nextConfig: NextConfig = {
  devIndicators: false, // the dev badge covers the Walk button on a phone-sized screen; errors still open their own overlay
  /* config options here */
  cacheComponents: true,
  partialPrefetching: true,
  // Old URLs land in the workspace shell. Query strings are kept.
  async redirects() {
    if (DEMO_ONLY)
      return ["/app/:path*", "/login", "/register", "/new", "/profile", "/projects/:path*"].map((source) => ({ source, destination: "/", permanent: false }));
    return [
      { source: "/projects/:id", destination: "/app/projects/:id", permanent: false },
      { source: "/new", destination: "/app/new", permanent: false },
      { source: "/profile", destination: "/app/profile", permanent: false },
    ];
  },
  async headers() {
    return [
      {
        source: "/:path*",
        headers: [
          { key: "X-Frame-Options", value: "DENY" },
          { key: "Content-Security-Policy", value: "frame-ancestors 'none'" },
          { key: "X-Content-Type-Options", value: "nosniff" },
          { key: "Referrer-Policy", value: "strict-origin-when-cross-origin" },
        ],
      },
      // static assets in public/: a day fresh, a week stale-while-revalidate (names are not hashed)
      { source: "/:dir(landing|furniture|materials|site|models)/:path*", headers: [{ key: "Cache-Control", value: "public, max-age=86400, stale-while-revalidate=604800" }] },
    ];
  },
  async rewrites() {
    return DEMO_ONLY ? [] : [{ source: "/api/:path*", destination: `${API_TARGET}/api/:path*` }];
  },
};

export default nextConfig;
