import AxeBuilder from "@axe-core/playwright";
import { expect, type Page } from "@playwright/test";

// Automated WCAG scan. Not proof of compliance: keyboard and snapshot checks stay manual.
// `known`: rule ids already failing on the untouched app (characterisation); each caller documents them.
export async function expectNoA11yViolations(page: Page, known: string[] = []) {
  await expect(page).toHaveTitle(/\S/); // a client navigation swaps <title>; scan the settled page, not the gap
  // a theme switch eases colours for ~400 ms (data-theming); axe's contrast check would read blended mid-fade colours
  await expect(page.locator("html")).not.toHaveAttribute("data-theming", /.*/, { timeout: 10_000 });
  // the same for entrance fades (list rows rise from opacity 0) and element colour transitions: wait for the finite ones to
  // end. A 2-core CI runner draws the landing 3D in software at a few frames a second, so they take far longer than their length.
  await expect.poll(() => page.evaluate(() => document.getAnimations().filter((a) => a.playState === "running" && a.effect?.getComputedTiming().iterations !== Infinity).length), { timeout: 45_000 }).toBe(0);
  const { violations } = await new AxeBuilder({ page }).withTags(["wcag2a", "wcag2aa", "wcag22aa"]).analyze();
  expect(violations.filter((v) => !known.includes(v.id)).map((v) => `${v.id}: ${v.nodes[0]?.target}`)).toEqual([]);
}
