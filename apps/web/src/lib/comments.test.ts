import { expect, test } from "vitest";
import { anchorNote, anchorText, commentError, pickTarget, postComment, targets, type Anchor, type Comment } from "./comments";

const anchor: Anchor = { projectId: "p", floorId: "floor-0", floorName: "Ground", generationId: "g", elementId: "wall-001", elementLabel: "Wall" };

test("targets: drafts are keyed by place, and another project's selection is never offered", () => {
  const [p, f, e] = targets("p", anchor);
  expect([p.floorId, f.floorId, f.elementId, e.elementId, e.generationId]).toEqual([undefined, "floor-0", undefined, "wall-001", "g"]);
  expect(new Set([p.key, f.key, e.key]).size).toBe(3);
  expect(targets("other", anchor)).toHaveLength(1);
});

test("a chosen kind that is gone gives no target, never another one", () => {
  const without = targets("p", { ...anchor, elementId: undefined });
  expect(pickTarget(without, { level: "element", byUser: false })).toBeNull();
  expect(pickTarget(targets("p", null), { level: "floor", byUser: true })).toBeNull();
  expect(pickTarget(without, undefined)?.level).toBe("floor");
});

test("a changed floor is said to be changed, not shown as the same element", () => {
  const c = { floor_id: "floor-0", floor_name: "Ground", element_id: "wall-001", anchor_state: "floor_changed" } as Comment;
  expect(anchorText(c)).toBe("On element wall-001, floor Ground");
  expect(anchorNote(c)).toContain("may now mean something else");
});

test("failures keep their status; a network failure is status 0", async () => {
  expect(commentError(429, "x")).toContain("Too many requests");
  const gone = await postComment("p", "hi", {}, async () => new Response('{"detail":"unknown project"}', { status: 404 }));
  expect(gone).toMatchObject({ ok: false, status: 404 });
  const down = await postComment("p", "hi", {}, async () => Promise.reject(new Error("down")));
  expect(down).toMatchObject({ ok: false, status: 0 });
});
