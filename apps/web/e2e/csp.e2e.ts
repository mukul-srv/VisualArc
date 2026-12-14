import { expect, test } from "@playwright/test";

test("pages send a nonce CSP and the 3D viewer runs under it", async ({ page }) => {
  const violations: string[] = [];
  page.on("console", (m) => { if (/Content Security Policy/i.test(m.text())) violations.push(m.text()); });
  const first = await page.goto("/viewer?model=demo_villa");
  const csp = first?.headers()["content-security-policy"] ?? "";
  expect(csp).toContain("'strict-dynamic'");
  const nonce = /'nonce-([^']+)'/.exec(csp)?.[1];
  expect(nonce).toBeTruthy();
  await expect(page.locator("canvas").first()).toBeVisible({ timeout: 60_000 });
  await page.waitForLoadState("networkidle");
  expect((await page.reload())?.headers()["content-security-policy"]).not.toContain(nonce!);
  expect(violations).toEqual([]);
});
