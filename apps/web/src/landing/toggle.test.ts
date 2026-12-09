import { expect, it } from "vitest";
import { THEME_KEY as APP_KEY, parseTheme } from "../lib/theme";
import { THEME_KEY, themeChoice } from "./toggle.js";

it("the landing toggle writes the key and values the app reads", () => {
  expect(THEME_KEY).toBe(APP_KEY);
  expect(parseTheme(themeChoice(true))).toBe("dark");
  expect(parseTheme(themeChoice(false))).toBe("light");
});
