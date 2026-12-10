import type { NextConfig } from "next";

// The browser only talks to this origin; /api/* is proxied to the FastAPI backend so the
// session cookie is first-party (SameSite=Lax). NEXT_PUBLIC_API_URL is the proxy target.
const API_TARGET = process.env.NEXT_PUBLIC_API_URL ?? "http://127.0.0.1:8000";

// Static demo host (no API): only the landing page and the sample viewer work.
const DEMO_ONLY = process.env.NEXT_PUBLIC_DEMO_ONLY === "1";

const nextConfig: NextConfig = {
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
    ];
  },
  async rewrites() {
    return DEMO_ONLY ? [] : [{ source: "/api/:path*", destination: `${API_TARGET}/api/:path*` }];
  },
};

export default nextConfig;
