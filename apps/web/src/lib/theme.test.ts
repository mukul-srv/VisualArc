import { describe, expect, it } from "vitest";
import { nextTheme, parseTheme, resolveTheme, themeInitScript, THEME_KEY } from "./theme";

describe("theme", () => {
  it("parses anything unknown as system", () => {
    expect(parseTheme("dark")).toBe("dark");
    expect(parseTheme("light")).toBe("light");
    expect(parseTheme("x")).toBe("system");
    expect(parseTheme(null)).toBe("system");
  });
  it("resolves system from the OS", () => {
    expect(resolveTheme("system", true)).toBe("dark");
    expect(resolveTheme("system", false)).toBe("light");
    expect(resolveTheme("light", true)).toBe("light");
    expect(resolveTheme("dark", false)).toBe("dark");
  });
  it("cycles system, light, dark", () => {
    expect(nextTheme("system")).toBe("light");
    expect(nextTheme("light")).toBe("dark");
    expect(nextTheme("dark")).toBe("system");
  });
  it("init script reads the same key", () => expect(themeInitScript).toContain(THEME_KEY));
});
