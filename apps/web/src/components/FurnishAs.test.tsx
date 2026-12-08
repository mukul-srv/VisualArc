import { renderToStaticMarkup } from "react-dom/server";
import { expect, test } from "vitest";
import { FurnishAs } from "./FurnishAs";

const rooms = [
  { room: "room-001", name: "Void", type: null, fitted: false },
  { room: "room-002", name: "Void", type: "store" as const, fitted: true },
];

test("an editor gets a labelled select per room; a reader only sees the choices", () => {
  const edit = renderToStaticMarkup(<FurnishAs floorName="Ground" rooms={rooms} onChoose={() => {}} />);
  expect(edit).toContain('aria-label="Furnish Void (room-001) as"');
  expect(edit).toContain("Leave empty");
  const read = renderToStaticMarkup(<FurnishAs floorName="Ground" rooms={rooms} />);
  expect(read).not.toContain("<select");
  expect(read).toContain("Store room");
  expect(renderToStaticMarkup(<FurnishAs floorName="Ground" rooms={[]} />)).toBe("");
});
