import { renderToStaticMarkup } from "react-dom/server";
import { expect, test } from "vitest";
import type { Preflight, Presets } from "../lib/api";
import type { FormValues } from "../lib/params";
import { initialRows } from "../lib/split";
import { UploadForm } from "./UploadForm";

const presets: Presets = {
  residential: { wall_height: 2700, ceiling_height: 2700, door_height: 2100, window_height: 1200, window_sill: 900, floor_to_floor: 3000 },
  commercial: { wall_height: 3000, ceiling_height: 2700, door_height: 2100, window_height: 1500, window_sill: 900, floor_to_floor: 3600 },
};
const form: FormValues = { buildingType: "residential", wallHeight: "", ceilingHeight: "", units: "", doorHeight: "", windowHeight: "", windowSill: "", scaleRatio: "" };
const cands = [0, 1].map((n) => ({
  key: `L${n}`,
  bbox: { min: [0, 0] as [number, number], max: [5000, 4000] as [number, number] },
  entity_counts: {},
  proposed_offset: { x: 0, y: 0, source: "inferred" as const },
}));
const pre = (o: Partial<Preflight> = {}): Preflight => ({ upload_id: "u", issues: [], needs: [], inventory: { layers: [], entity_counts: {} }, ...o });

const render = (p: Preflight, f: FormValues = form, over: { exclude?: number; target?: string } = {}) =>
  renderToStaticMarkup(
    <UploadForm
      pre={p}
      form={f}
      setForm={() => {}}
      presets={presets}
      rows={initialRows(p.floor_candidates ?? []).map((r, i) => ({ ...r, exclude: i === over.exclude }))}
      setRow={() => {}}
      projectName=""
      setProjectName={() => {}}
      proj={{ on: over.target !== undefined, target: over.target ?? "", floorName: "", elevation: "" }}
      setProj={() => {}}
      errors={[]}
      disabled={false}
      onSubmit={() => {}}
    />,
  );
// everything outside the Advanced <details> is what a normal user sees
const general = (html: string) => html.replace(/<details[\s\S]*<\/details>/, "");

test("General shows only the check button; building type sits in More options (Residential preselected)", () => {
  const g = general(render(pre()));
  expect(g).toContain("Check my plan");
  expect(g).not.toMatch(/value="residential"|Wall height|Ceiling height|Door height|Window|elevation|Offset|Add to a project|<select/i);
  const html = render(pre());
  expect(html.match(/<input[^>]*value="residential"[^>]*>/)?.[0]).toContain("checked");
  expect(html.match(/<input[^>]*value="commercial"[^>]*>/)?.[0]).not.toContain("checked");
});

test("the unit the drawing makes sense in is one tap away, never chosen silently", () => {
  const issue = { code: "units_missing", severity: "blocking" as const, message: "m", sources: [], suggestions: [{ kind: "units" as const, value: "cm", label: "use units cm" }] };
  const p = pre({ needs: ["units"], issues: [issue] });
  expect(render(p)).toContain("Use cm</button>");
  expect(render(p)).not.toMatch(/<option[^>]*selected[^>]*>cm/);
  expect(render(p, { ...form, units: "cm" })).not.toContain("Use cm</button>");
  expect(render(pre({ issues: [{ ...issue, code: "units_inferred", severity: "warning", suggestions: [] }] }))).toContain("keep the unit worked out");
});

test("units question appears in General only when the DXF lacks units", () => {
  expect(general(render(pre()))).not.toContain("What unit was this drawing made in?");
  const g = general(render(pre({ needs: ["units"] })));
  expect(g).toContain("What unit was this drawing made in?");
  expect(g).toContain("<select");
});

test("Advanced is collapsed by default and holds the expert controls with preset placeholders", () => {
  const html = render(pre());
  expect(html).toContain("<details");
  expect(html).not.toMatch(/<details[^>]*\bopen\b/);
  expect(html).toContain("More options");
  for (const label of ["Wall height", "Ceiling height", "Door height", "Window height", "Window sill", "Add to a project"]) {
    expect(html).toContain(label);
    expect(general(html)).not.toContain(label);
  }
  expect(html).toContain('placeholder="default 2700"');
  expect(render(pre(), { ...form, buildingType: "commercial" })).toContain('placeholder="default 3000"');
});

test("split: floor list shows Build + Name only in General; elevation and offsets are Advanced", () => {
  const html = render(pre({ floor_candidates: cands }));
  const g = general(html);
  expect(g).toContain("Build L0");
  expect(g).toContain("Name L0");
  expect(g).toContain("Project name");
  expect(g).not.toMatch(/Elevation|Offset/);
  expect(html).toContain("Elevation L1");
  expect(html).toContain("Offset X L1");
  expect(html).toContain('placeholder="default 3000"'); // second floor: order index 1 x residential 3000
});

test("an excluded floor row has no elevation placeholder", () => {
  const html = render(pre({ floor_candidates: cands }), form, { exclude: 0 });
  expect(html.match(/<input[^>]*aria-label="Elevation L0"[^>]*>/)?.[0]).not.toContain("placeholder");
  expect(html.match(/<input[^>]*aria-label="Elevation L1"[^>]*>/)?.[0]).toContain('placeholder="default 0"'); // first kept floor
});

test("project elevation placeholder: first floor of a new project says default 0", () => {
  expect(render(pre(), form, { target: "New house" })).toContain('placeholder="default 0"');
  expect(render(pre(), form, { target: "a".repeat(32) })).toContain('placeholder="default highest floor + 3000"');
});

test("adding to a project offers a picker with New project, not a raw id field", () => {
  const h = render(pre(), form, { target: "" });
  expect(h).toContain("New project…");
  expect(h).toContain("New project name");
  expect(h).not.toContain("Project id");
});
