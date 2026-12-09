import { describe, expect, it } from "vitest";
import { nextTheme, parseTheme, resolveTheme, themeInitScript, THEME_KEY } from "./theme";

describe("theme", () => {
  it("parses only light and dark", () => {
    expect(parseTheme("dark")).toBe("dark");
    expect(parseTheme("light")).toBe("light");
    expect(parseTheme("system")).toBeNull();
    expect(parseTheme(null)).toBeNull();
  });
  it("follows the OS only when nothing valid is stored (a legacy system too)", () => {
    expect(resolveTheme(null, true)).toBe("dark");
    expect(resolveTheme("system", false)).toBe("light");
    expect(resolveTheme("system", true)).toBe("dark");
    expect(resolveTheme("light", true)).toBe("light");
    expect(resolveTheme("dark", false)).toBe("dark");
  });
  it("toggles between light and dark", () => {
    expect(nextTheme("light")).toBe("dark");
    expect(nextTheme("dark")).toBe("light");
  });
  it("init script reads the same key and replaces a stored system", () => {
    expect(themeInitScript).toContain(THEME_KEY);
    expect(themeInitScript).toContain('p==="system"');
  });
});
