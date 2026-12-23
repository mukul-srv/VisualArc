import { NextResponse, type NextRequest } from "next/server";
import { contentSecurityPolicy } from "@/lib/csp";

/** A fresh script nonce per page request; Next reads it from the request's policy and stamps its own scripts. */
export function proxy(request: NextRequest) {
  const nonce = btoa(crypto.randomUUID());
  const csp = contentSecurityPolicy(nonce, process.env.NODE_ENV === "development");
  const headers = new Headers(request.headers);
  headers.set("x-nonce", nonce);
  headers.set("Content-Security-Policy", csp);
  const response = NextResponse.next({ request: { headers } });
  response.headers.set("Content-Security-Policy", csp);
  return response;
}

// pages only: not the API proxy, build assets or known static file types in public/ (a dotted page path still gets the CSP)
export const config = { matcher: "/((?!api/|_next/static|_next/image|.*\\.(?:glb|jpg|jpeg|png|webp|svg|ico|js|json|md|txt|wasm|css|map|woff2?)$).*)" };
