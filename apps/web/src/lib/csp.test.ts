import { expect, test } from "vitest";
import { contentSecurityPolicy } from "./csp";

test("scripts need the request's nonce; eval is for dev only", () => {
  const prod = contentSecurityPolicy("abc", false);
  expect(prod).toContain("script-src 'self' 'nonce-abc' 'strict-dynamic'");
  expect(prod).not.toContain("'unsafe-eval'");
  expect(prod).not.toContain("'unsafe-inline'");
  expect(contentSecurityPolicy("abc", true)).toContain("'unsafe-eval'");
});
