import type { NextConfig } from "next";

// The browser only talks to this origin; /api/* is proxied to the FastAPI backend so the
// session cookie is first-party (SameSite=Lax). NEXT_PUBLIC_API_URL is the proxy target.
const API_TARGET = process.env.NEXT_PUBLIC_API_URL ?? "http://127.0.0.1:8000";

const nextConfig: NextConfig = {
  /* config options here */
  cacheComponents: true,
  partialPrefetching: true,
  // Old URLs land in the workspace shell. `/` stays a redirect until a landing page exists. Query strings are kept.
  async redirects() {
    return [
      { source: "/", destination: "/app", permanent: false },
      { source: "/projects/:id", destination: "/app/projects/:id", permanent: false },
      { source: "/new", destination: "/app/new", permanent: false },
      { source: "/profile", destination: "/app/profile", permanent: false },
    ];
  },
  async rewrites() {
    return [{ source: "/api/:path*", destination: `${API_TARGET}/api/:path*` }];
  },
};

export default nextConfig;
