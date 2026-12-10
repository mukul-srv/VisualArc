import { expect, test } from "vitest";
import nextConfig from "../../next.config";

test("every route gets the basic security headers", async () => {
  const rules = await nextConfig.headers!();
  const all = rules.find((r) => r.source === "/:path*")!;
  const h = Object.fromEntries(all.headers.map((x) => [x.key, x.value]));
  expect(h["X-Frame-Options"]).toBe("DENY");
  expect(h["Content-Security-Policy"]).toBe("frame-ancestors 'none'");
  expect(h["X-Content-Type-Options"]).toBe("nosniff");
  expect(h["Referrer-Policy"]).toBe("strict-origin-when-cross-origin");
});
