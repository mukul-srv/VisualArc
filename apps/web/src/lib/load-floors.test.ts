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
});
