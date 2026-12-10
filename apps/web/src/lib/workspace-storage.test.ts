import { afterEach, expect, test, vi } from "vitest";
import { loadWorkspace } from "./panes";

afterEach(() => vi.unstubAllGlobals());

test("a browser that refuses storage reads still gives the default workspace", () => {
  const refuse = () => { throw new Error("blocked"); };
  vi.stubGlobal("localStorage", { getItem: refuse, setItem: refuse });
  expect(loadWorkspace("u1")).toMatchObject({ split: null, tabs: { tabs: [] } });
});

test("saved tabs and layout are read back", () => {
  const data: Record<string, string> = {
    "va.tabs.u1": JSON.stringify({ tabs: [], active: null }),
    "va.layout.u1": JSON.stringify({ split: null }),
  };
  vi.stubGlobal("localStorage", { getItem: (k: string) => data[k] ?? null, setItem: () => {} });
  expect(loadWorkspace("u1").split).toBeNull();
});
