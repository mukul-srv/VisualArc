import { expect, test, vi } from "vitest";
import { createSearchIndex, searchGaps, searchHits, SESSION_ENDED, type ProjectIndex } from "./search";
import type { ProjectSummary } from "./projects";

const p = (id: string, updated_at = "1") => ({ id, name: `House ${id}`, floor_count: 1, version: 1, updated_at, thumbnail: null }) as ProjectSummary;
const manifest = (id: string) => ({ id, name: id, floors: [{ id: "f1", name: "Ground", generation_id: "a".repeat(32), elevation: { value: 0, unit: "mm", source: "defaulted" } }] });
const canonical = { buildings: [{ floors: [{ rooms: [{ id: "r1", name: "Kitchen" }] }] }] };
const server = (status: Record<string, number> = {}) =>
  vi.fn(async (url: string | URL | Request) => {
    const u = String(url);
    const kind = u.includes("/canonical") ? "canonical" : u.split("/").pop()!;
    return new Response(JSON.stringify(status[kind] ? { detail: `no ${status[kind]}` } : kind === "canonical" ? canonical : manifest(kind)), { status: status[kind] ?? 200 });
  });
const run = async (index: ReturnType<typeof createSearchIndex>, list: ProjectSummary[]) => {
  const got: Record<string, ProjectIndex> = {};
  await index.fill(list, (id, d) => (got[id] = d));
  return got;
};

test("finds projects, floors and rooms; caches until the project changes or the cache is cleared", async () => {
  const f = server();
  const index = createSearchIndex(f);
  const got = await run(index, [p("a")]);
  expect(searchHits([p("a")], got, "").map((h) => h.id)).toEqual(["p:a"]);
  expect(searchHits([p("a")], got, "kitch ground").map((h) => h.id)).toEqual(["r:a:f1:r1"]);
  expect(searchHits([p("a")], got, "ground")[0]).toMatchObject({ id: "f:a:f1", href: "/app/projects/a/model?floor=f1" });
  expect(searchHits([], got, "kitchen")).toEqual([]); // a project no longer listed is not searched
  await run(index, [p("a")]);
  expect(f).toHaveBeenCalledTimes(2);
  await run(index, [p("a", "2")]);
  expect(f).toHaveBeenCalledTimes(4);
  index.clear();
  await run(index, [p("a", "2")]);
  expect(f).toHaveBeenCalledTimes(6);
});

test("failures are labelled and retried; 401 and 429 stop the search", async () => {
  for (const code of [403, 404, 503]) {
    const f = server({ a: code });
    const index = createSearchIndex(f);
    const got = await run(index, [p("a"), p("b")]);
    expect(searchGaps([p("a"), p("b")], got)).toContain(`1 of 2 projects could not be fully searched (no ${code})`);
    const again = await run(index, [p("a"), p("b")]);
    expect(f).toHaveBeenCalledTimes(code === 503 ? 4 : 3); // only a transient failure is asked again
    expect(searchGaps([p("a"), p("b")], again)).toContain(`(no ${code})`);
  }
  for (const code of [401, 429]) {
    const f = server({ canonical: code });
    const got = await run(createSearchIndex(f), [p("a"), p("b")]);
    expect(f).toHaveBeenCalledTimes(2);
    expect(searchGaps([p("a"), p("b")], got)).toContain("1 of 2 projects could not be fully searched");
    expect(searchGaps([p("a"), p("b")], got)).toContain("Not searched: 1.");
    if (code === 401) expect(got.a.error).toBe(SESSION_ENDED);
  }
  const offline = await run(createSearchIndex(vi.fn(async () => { throw new Error("down"); })), [p("a")]);
  expect(offline.a.error).toContain("Cannot reach the API");
});

test("a transient floor failure is retried even when a later floor is gone for good", async () => {
  const two = { ...manifest("a"), floors: ["b", "c"].map((c) => ({ ...manifest("a").floors[0], id: c, generation_id: c.repeat(32) })) };
  const f = vi.fn(async (url: string | URL | Request) => {
    const u = String(url);
    if (!u.includes("/canonical")) return new Response(JSON.stringify(two));
    return new Response("{}", { status: u.includes("b".repeat(32)) ? 503 : 404 });
  });
  const index = createSearchIndex(f);
  await run(index, [p("a")]);
  await run(index, [p("a")]);
  expect(f).toHaveBeenCalledTimes(6);
});

test("a load that finishes after a clear does not refill the cache", async () => {
  const f = server();
  const index = createSearchIndex(f);
  const pending = run(index, [p("a")]);
  index.clear();
  await pending;
  await run(index, [p("a")]);
  expect(f).toHaveBeenCalledTimes(4);
});

test("a project's floors are read a few at a time, never all at once", async () => {
  const floors = Array.from({ length: 9 }, (_, i) => ({ id: `f${i}`, name: `F${i}`, generation_id: String(i).repeat(32), elevation: { value: i * 3000, unit: "mm", source: "defaulted" } }));
  let now = 0, peak = 0;
  const f = vi.fn(async (url: string | URL | Request) => {
    if (!String(url).includes("/canonical")) return new Response(JSON.stringify({ id: "a", name: "a", floors }));
    peak = Math.max(peak, ++now);
    await new Promise((r) => setTimeout(r, 5));
    now--;
    return new Response(JSON.stringify(canonical));
  }) as unknown as typeof fetch;
  const got = await run(createSearchIndex(f), [p("a")]);
  expect(got.a.floors.every((x) => x.rooms?.length === 1)).toBe(true);
  expect(peak).toBeGreaterThan(1);
  expect(peak).toBeLessThanOrEqual(4);
});
