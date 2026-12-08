import { expect, test } from "@playwright/test";
import { generateFixture } from "./helpers";

const EXPECT = { timeout: 30_000 };

// A file and browser of its own: path tracing on CI's software GPU can leave the GPU process busy after the
// test ends, and the next test in the same browser then gets no frames. Its own launch options give it its
// own worker, whose browser closes with it.
test.use({ launchOptions: { args: ["--js-flags=--expose-gc"] } });

test("render dialog is dropped when its tab goes inactive mid-render", async ({ page }) => {
  test.setTimeout(150_000);
  await generateFixture(page);
  await expect(page.getByRole("toolbar", { name: "Viewer tools" })).toBeVisible({ timeout: 60_000 });
  await page.getByRole("complementary", { name: "Inspector" }).getByRole("button", { name: "Render / screenshot…" }).click();
  const dialog = page.getByRole("dialog", { name: "Render" });
  await expect(dialog).toBeVisible(EXPECT);
  // CI traces on a software GPU: back-to-back samples starve the page for minutes, so space the frames out
  await page.evaluate(() => {
    const frame = window.requestAnimationFrame.bind(window);
    window.requestAnimationFrame = (cb) => window.setTimeout(() => frame(cb), 1000);
  });
  await dialog.getByRole("button", { name: "Start render" }).click();
  await page.evaluate(() => history.back()); // the modal covers the tab strip; leave through history
  await expect(dialog).toHaveCount(0, EXPECT);
  await page.evaluate(() => history.forward());
  await expect(page.getByRole("toolbar", { name: "Viewer tools" })).toBeVisible({ timeout: 60_000 });
});
