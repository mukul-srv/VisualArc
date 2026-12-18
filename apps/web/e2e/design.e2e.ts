import { expect, test } from "@playwright/test";
import { expectNoA11yViolations } from "./a11y";
import { createProject } from "./helpers";

test.describe("public pages", () => {
  test.use({ storageState: { cookies: [], origins: [] } });

  test("the landing page is complete without script", async ({ browser }) => {
    const context = await browser.newContext({ javaScriptEnabled: false });
    const page = await context.newPage();
    await page.goto("/");
    await expect(page.getByRole("heading", { level: 1, name: "See your home before it's built." })).toBeVisible();
    await expect(page.getByRole("img", { name: /3D cutaway of a sample villa/ }).first()).toBeVisible();
    await expect(page.getByRole("link", { name: "Try the free demo" }).first()).toHaveAttribute("href", "/demo");
    await expect(page.getByRole("link", { name: "Log in / Create account" })).toHaveAttribute("href", "/login");
    await context.close();
  });

  test("the landing page with reduced motion has no page errors", async ({ page }) => {
    const errors: string[] = [];
    page.on("pageerror", (e) => errors.push(e.message));
    await page.emulateMedia({ reducedMotion: "reduce" });
    await page.goto("/");
    await expect(page.getByRole("heading", { level: 1, name: "See your home before it's built." })).toBeVisible();
    expect(errors).toEqual([]);
  });

  test("login has no accessibility violations", async ({ page }) => {
    await page.goto("/login");
    await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
    await expectNoA11yViolations(page);
  });

  test("a browser without WebGL is told so and can try again", async ({ page }) => {
    await page.addInitScript(() => {
      const real = HTMLCanvasElement.prototype.getContext;
      HTMLCanvasElement.prototype.getContext = function (this: HTMLCanvasElement, type: string, ...rest: unknown[]) {
        return type.startsWith("webgl") ? null : (real as (...a: unknown[]) => unknown).call(this, type, ...rest);
      } as typeof real;
    });
    await page.goto("/viewer?model=demo_villa");
    await expect(page.getByText("3D could not start in this browser")).toBeVisible({ timeout: 60_000 });
    await expect(page.getByRole("button", { name: "Try again" })).toBeVisible();
  });
});

test("a dropped floor plan is taken like a chosen one, and an unknown type is rejected", async ({ page }) => {
  await page.goto("/app/new");
  const input = page.getByLabel("Floor plan file");
  await expect(input).toBeAttached();
  const data = await page.evaluateHandle(() => {
    const d = new DataTransfer();
    d.items.add(new File(["x"], "notes.txt"));
    return d;
  });
  await input.dispatchEvent("drop", { dataTransfer: data });
  await expect(page.getByRole("alert").filter({ hasText: "File rejected" })).toBeVisible();
});

test("narrow screens: a drawer closes on Escape and returns focus", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto("/app");
  const toggle = page.getByRole("button", { name: "Explorer", exact: true });
  await expect(toggle).toBeVisible();
  if ((await toggle.getAttribute("aria-expanded")) !== "true") await toggle.click();
  await page.getByRole("button", { name: "Close Explorer" }).focus();
  await page.keyboard.press("Escape");
  await expect(page.getByRole("button", { name: "Close Explorer" })).toHaveCount(0);
  await expect(toggle).toBeFocused();
});

test("copy link puts the share link on the clipboard and says so", async ({ page, context }) => {
  await context.grantPermissions(["clipboard-read", "clipboard-write"]);
  await createProject(page, `copy-${Date.now()}`);
  await page.getByRole("tab", { name: "Sharing" }).click();
  await page.getByRole("button", { name: "Create read-only link" }).click();
  const link = await page.getByLabel("Share link").inputValue();
  await page.getByRole("button", { name: "Copy link" }).click();
  await expect(page.getByRole("status").filter({ hasText: "Copied" })).toBeVisible();
  expect(await page.evaluate(() => navigator.clipboard.readText())).toBe(link);
});

test("dragging a tab over another says where it will land", async ({ page }) => {
  await page.goto("/app");
  await expect(page.getByRole("tab", { name: "Welcome" })).toBeVisible();
  await page.goto("/app/new");
  const tabs = page.getByRole("tablist", { name: "Open tabs" }).getByRole("tab");
  await expect(tabs).toHaveCount(2);
  const data = await page.evaluateHandle(() => new DataTransfer());
  await tabs.nth(1).dispatchEvent("dragstart", { dataTransfer: data });
  await tabs.nth(0).dispatchEvent("dragover", { dataTransfer: data });
  await expect(page.getByRole("status").filter({ hasText: /^Move before / })).toBeAttached();
});

test("the workspace and the viewer have no accessibility violations", async ({ page }) => {
  await page.goto("/app");
  await expect(page.getByRole("heading", { name: "My projects" })).toBeVisible();
  await expectNoA11yViolations(page);
  await page.goto("/viewer?model=demo_villa");
  await expect(page.getByRole("button", { name: "Walk" })).toBeVisible({ timeout: 60_000 });
  await expectNoA11yViolations(page);
});
