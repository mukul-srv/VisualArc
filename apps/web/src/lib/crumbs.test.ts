import { expect, test } from "vitest";
import { crumbTrail } from "./crumbs";

const project = { id: "p", name: "Villa" };

test("project links to its page; floor and room follow only when known", () => {
  expect(crumbTrail({ project })).toEqual([{ label: "Villa", href: "/app/projects/p" }]);
  expect(crumbTrail({ project, floor: null, room: null })).toHaveLength(1);
  expect(crumbTrail({ project, floor: { name: "Ground", href: "/app/projects/p/plan/f" }, room: "Kitchen" })).toEqual([
    { label: "Villa", href: "/app/projects/p" },
    { label: "Ground", href: "/app/projects/p/plan/f" },
    { label: "Kitchen" },
  ]);
});
