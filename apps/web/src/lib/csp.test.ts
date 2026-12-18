import { expect, test } from "vitest";
import { contentSecurityPolicy } from "./csp";

test("scripts need the request's nonce; eval is for dev only", () => {
  const prod = contentSecurityPolicy("abc", false);
  expect(prod).toContain("script-src 'self' 'nonce-abc' 'strict-dynamic'");
  expect(prod).not.toContain("'unsafe-eval'");
  expect(prod.split("; ").find((d) => d.startsWith("script-src"))).not.toContain("'unsafe-inline'");
  expect(contentSecurityPolicy("abc", true)).toContain("'unsafe-eval'");
});

test("everything defaults to same-origin; no broad sources or script unsafe-inline", () => {
  const prod = contentSecurityPolicy("abc", false);
  const d = Object.fromEntries(prod.split("; ").map((x) => [x.split(" ")[0], x.split(" ").slice(1)]));
  expect(d["default-src"]).toEqual(["'self'"]);
  expect(d["form-action"]).toEqual(["'self'"]);
  expect(d["img-src"]).toEqual(["'self'", "data:", "blob:"]);
  expect(d["connect-src"]).toEqual(["'self'", "blob:", "data:"]);
  expect(d["script-src"]).not.toContain("'unsafe-inline'");
  expect(prod).not.toMatch(/\*|https?:/);
  expect(contentSecurityPolicy("abc", true)).toContain("connect-src 'self' blob: data: ws: wss:");
});
