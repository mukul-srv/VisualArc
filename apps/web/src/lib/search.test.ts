import { expect, test, vi } from "vitest";
import { createSearchIndex, searchGaps, searchHits, type ProjectIndex } from "./search";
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
    await run(index, [p("a"), p("b")]);
    expect(f).toHaveBeenCalledTimes(4); // a twice (not cached), b manifest + rooms once
  }
  for (const code of [401, 429]) {
    const f = server({ canonical: code });
    const got = await run(createSearchIndex(f), [p("a"), p("b")]);
    expect(f).toHaveBeenCalledTimes(2);
    expect(searchGaps([p("a"), p("b")], got)).toContain("2 of 2");
  }
  const offline = await run(createSearchIndex(vi.fn(async () => { throw new Error("down"); })), [p("a")]);
  expect(offline.a.error).toContain("Cannot reach the API");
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
