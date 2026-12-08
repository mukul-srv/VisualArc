import { expect, it } from "vitest";
import { parseManifest } from "./project";
import { addViewpoint, createViews, deleteViewpoint, parseViewpoints, type Viewpoint } from "./viewpoints";

const v = (id: string): Viewpoint => ({ id, name: id, floor_id: "floor-0", pos: [1, 2, 3], yaw: 0, pitch: 0 });

it("keeps only well-formed viewpoints, also through the manifest", () => {
  const bad = [null, { ...v("x"), pos: [1, 2] }, { ...v("y"), yaw: "1" }, { ...v("z"), name: 3 }, { ...v("w"), pos: [1, 2, null] }];
  expect(parseViewpoints([v("a"), ...bad])).toEqual([v("a")]);
  expect(parseViewpoints({})).toEqual([]);
  expect(parseManifest({ id: "p", name: "P", floors: [], viewpoints: [v("a"), {}] })!.viewpoints).toEqual([v("a")]);
});

it("sends one viewpoint per request", async () => {
  const calls: [string, string | undefined][] = [];
  const f = (async (u: string, i?: RequestInit) => (calls.push([u, i?.method]), new Response('{"viewpoints":[]}'))) as typeof fetch;
  await addViewpoint("p", v("a"), f);
  await deleteViewpoint("p", "a/b", f);
  expect(calls.map(([u, m]) => [u.split("/api/v1/")[1], m])).toEqual([["projects/p/viewpoints", "POST"], ["projects/p/viewpoints/a%2Fb", "DELETE"]]);
});

it("saves in order, ignores a refresh meanwhile, and reports failures", async () => {
  let shown: Viewpoint[] = [];
  const errors: string[] = [];
  const views = createViews((x) => (shown = x), (m) => errors.push(m));
  let release!: () => void;
  const held = new Promise<void>((r) => (release = r));
  const order: string[] = [];
  views.reset("p", []);
  const first = views.run("p", async () => (await held, order.push("first"), { ok: true, viewpoints: [v("a")] }));
  const second = views.run("p", async () => (order.push("second"), { ok: true, viewpoints: [v("a"), v("b")] }));
  views.reset("p", [v("stale")]);
  expect(shown).toEqual([]);
  release();
  expect(await Promise.all([first, second])).toEqual([true, true]);
  expect(order).toEqual(["first", "second"]);
  expect(shown.map((x) => x.id)).toEqual(["a", "b"]);

  const fail = (kind: "not_found" | "error") => async () => ({ ok: false as const, kind, message: kind, issues: [] });
  await views.run("p", fail("error"), "a");
  expect(shown).toHaveLength(2);
  await views.run("p", fail("not_found"), "a");
  expect(shown.map((x) => x.id)).toEqual(["b"]);
  await views.run("p", () => Promise.reject(new SyntaxError()));
  expect(errors).toEqual(["error", "not_found", "The server sent an unreadable answer."]);
});

it("drops another project's reply and lets the new project's list in at once", async () => {
  let shown: Viewpoint[] = [];
  const errors: string[] = [];
  const views = createViews((x) => (shown = x), (m) => errors.push(m));
  views.reset("old", [v("a")]);
  let release!: () => void;
  const held = new Promise<void>((r) => (release = r));
  const late = views.run("old", async () => (await held, { ok: true, viewpoints: [v("a"), v("b")] }));
  const lost = views.run("old", async () => ({ ok: false, kind: "error", message: "x", issues: [] }));
  views.reset("new", [v("n")]);
  expect(shown).toEqual([v("n")]);
  release();
  await Promise.all([late, lost]);
  expect(shown).toEqual([v("n")]);
  expect(errors).toEqual([]);
  views.reset("new", [v("m")]); // nothing left pending
  expect(shown).toEqual([v("m")]);
});

it("is not stuck after a callback throws", async () => {
  let shown: Viewpoint[] = [];
  const views = createViews((x) => (shown = x), () => {
    throw new Error("boom");
  });
  views.reset("p", []);
  await expect(views.run("p", async () => ({ ok: false, kind: "error", message: "x", issues: [] }))).rejects.toThrow("boom");
  views.reset("p", [v("a")]);
  expect(shown).toEqual([v("a")]);
  await views.run("p", async () => ({ ok: true, viewpoints: [] }));
  expect(shown).toEqual([]);
});
