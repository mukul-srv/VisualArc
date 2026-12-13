import { expect, test } from "@playwright/test";

// The notice shows as soon as a .dwg is chosen, before and whatever the upload answers, so the bytes need not be a real drawing.
test("the DWG notice shows in place, dismisses, and comes back for the next .dwg", async ({ page }) => {
  await page.goto("/new");
  const pick = (name: string) => page.getByLabel("Floor plan file").setInputFiles({ name, mimeType: "application/octet-stream", buffer: Buffer.from("AC1032") });
  const notice = page.getByRole("status").filter({ hasText: "DXF reads best" });
  await pick("plan.dwg");
  await expect(notice).toBeVisible();
  await notice.getByRole("button", { name: "Dismiss" }).click();
  await expect(notice).toBeHidden();
  await pick("other.dwg");
  await expect(notice).toBeVisible();
});
