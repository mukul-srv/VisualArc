import { describe, expect, it } from "vitest";
import { loadFloors } from "./load-floors";

describe("loadFloors", () => {
  it("keeps good floors when one fails and reports monotone progress", async () => {
    const seen: number[] = [];
    const out = await loadFloors(
      ["a", "bad", "c"],
      async (u, bytes) => {
        bytes(1, 2);
        if (u === "bad") throw new Error("x");
        return u;
      },
      (f) => seen.push(f),
    );
    expect(out.map((r) => r.ok)).toEqual([true, false, true]);
    expect(seen.at(-1)).toBe(1);
    expect(seen).toEqual([...seen].sort((a, b) => a - b));
  });
  it("does not count unknown sizes", async () => {
    const seen: number[] = [];
    await loadFloors(["a"], async (_u, bytes) => (bytes(5, 0), 1), (f) => seen.push(f));
    expect(seen[0]).toBe(0);
  });
  it("reveals in url order, a failure does not block later floors", async () => {
    const order: string[] = [];
    const gate: Record<string, () => void> = {};
    const wait = (u: string) => new Promise<void>((res) => (gate[u] = res));
    const run = loadFloors(
      ["g", "bad", "top"],
      async (u) => {
        await wait(u);
        if (u === "bad") throw new Error("x");
        return u;
      },
      () => {},
      (i, r) => order.push(`${i}${r.ok ? "+" : "-"}`),
    );
    await Promise.resolve();
    gate.top();
    gate.bad();
    await new Promise((r) => setTimeout(r));
    expect(order).toEqual([]); // ground floor still loading: nothing reveals ahead of it
    gate.g();
    await run;
    expect(order).toEqual(["0+", "1-", "2+"]);
  });
});
