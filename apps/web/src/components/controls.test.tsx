import { renderToStaticMarkup } from "react-dom/server";
import { expect, test } from "vitest";
import { visibleControls } from "../lib/controls";
import { FloorList, ProjectTabs, ProjectToolbar } from "./ProjectParts";
import { ProjectList, RecentList } from "./lists";
import { ConventionsPanel } from "./ConventionsPanel";
import { UploadForm } from "./UploadForm";
import { Dock } from "./viewer/Dock";
import { NO_BAKE } from "../lib/bake";
import { Hint } from "./Hint";
import { viewerNotes } from "./viewer/ModelInfo";
import { EMPTY_FORM, NO_TARGET } from "../lib/upload-state";

const id = "a".repeat(32);
const floors = [
  { id: "floor-0", name: "Ground", elevation: { value: 0, unit: "mm", source: "user_provided" as const }, generation_id: "b".repeat(32) },
  { id: "floor-1", name: "First", elevation: { value: 3000, unit: "mm", source: "user_provided" as const }, generation_id: "c".repeat(32) },
];
const project = { id, role: "owner", name: "House", floor_count: 2, version: 3, updated_at: "2026-05-01T10:20:30+00:00", thumbnail: null };
const standalone = { name: "Villa.dxf", generation_id: "d".repeat(32), created_at: "2026-05-01T10:20:30+00:00", project_id: null, project_name: null, floor_id: null, floor_name: null };

test("the counter ignores closed details but keeps their summary", () => {
  expect(visibleControls('<a href="/">x</a><details><summary>More</summary><button>a</button><button>b</button></details>')).toBe(2);
  expect(visibleControls('<details open=""><summary>S</summary><button>a</button></details>')).toBe(2);
});

const dock = (extra: Partial<Parameters<typeof Dock>[0]> = {}) =>
  renderToStaticMarkup(<Dock walking={false} top={false} measuring={false} roofPresent roofOn onWalk={() => {}} onRoof={() => {}} onTop={() => {}} onMeasure={() => {}} onLighting={() => {}} quality="medium" onQuality={() => {}} onLight={() => {}} bake={NO_BAKE} {...extra} />);

// Controls visible at first glance per screen (owner), counted without the bodies of closed folds.
// Before the simplification: nav 4, project row 5, recent row 4, project toolbar 5, tabs 5, floor list 6
// (2 floors), upload form 4, conventions panel 1 + one select per unmapped layer, viewer toolbar 4 (now 3), then the
// viewer dock: Walk and Inside plus the View, Scene and More menus (their items sit one open away).
// projectToolbar 3 -> 4: UX spec makes the owner Share action a visible toolbar button (was inside More).
// Kept as upper bounds so the screens do not grow back; every control still exists, one click away.
const MAX = { projectRow: 3, recentRow: 3, projectToolbar: 4, projectTabs: 4, uploadForm: 4, conventions: 1, viewerToolbar: 5, floorList: 4 };

test("first-glance control counts stay low", () => {
  const counts = {
    projectRow: visibleControls(renderToStaticMarkup(<ProjectList projects={[project]} onDelete={() => {}} />)),
    recentRow: visibleControls(renderToStaticMarkup(<RecentList items={[standalone]} onSave={() => {}} onDelete={() => {}} />)),
    projectToolbar: visibleControls(renderToStaticMarkup(<ProjectToolbar id={id} role="owner" floors={floors} onAddFloor={() => {}} onShare={() => {}} onDelete={() => {}} />)),
    projectTabs: visibleControls(renderToStaticMarkup(<ProjectTabs role="owner" tab="floors" onSelect={() => {}} />)),
    uploadForm: visibleControls(renderToStaticMarkup(<UploadForm pre={{ upload_id: id, needs: [], inventory: { layers: [], entity_counts: {} }, issues: [] } as never} form={EMPTY_FORM} setForm={() => {}} presets={null} rows={[]} setRow={() => {}} projectName="" setProjectName={() => {}} proj={NO_TARGET} setProj={() => {}} errors={[]} disabled={false} onSubmit={() => {}} />)),
    conventions: visibleControls(renderToStaticMarkup(<ConventionsPanel spec={{ preset: "aia", mapping: {} }} setSpec={() => {}} presets={[{ id: "aia", label: "AIA", source: "s", layers: {} }]} roles={["wall", "floor"]} layers={[]} />)),
    viewerToolbar: visibleControls(dock({ staged: 3, stagedOn: true, onCut: () => {} })),
    floorList: visibleControls(renderToStaticMarkup(<FloorList projectId={id} floors={floors} role="owner" onRename={() => {}} onRemove={() => {}} />)),
  };
  for (const [k, v] of Object.entries(counts)) expect(v, k).toBeLessThanOrEqual(MAX[k as keyof typeof MAX]);
});

test("nothing was removed: every moved action is still in the markup, behind its menu", () => {
  const row = renderToStaticMarkup(<ProjectList projects={[project]} onDelete={() => {}} />);
  for (const t of ["Open", "Add floor", "Share", "Delete"]) expect(row).toContain(t);
  const toolbar = renderToStaticMarkup(<ProjectToolbar id={id} role="owner" floors={floors} onAddFloor={() => {}} onShare={() => {}} onDelete={() => {}} />);
  // Rename moved next to the project title (ProjectView), so it is no longer a toolbar control
  for (const t of ["Open in viewer", "Add floor", "Share", "Delete"]) expect(toolbar).toContain(t);
  const viewer = dock();
  for (const t of ["Walk", "Roof", "Top-down", "Measure", "Quality", "Time of day and lights"]) expect(viewer).toContain(t);
  // a house with a roof opens with it on and has one button that looks inside; without a roof the cut is in the View menu
  expect(dock({ onCut: () => {}, cutOn: true })).toMatch(/aria-pressed="true"[^>]*>(?:(?!<\/button>).)*Inside/);
  expect(dock({ onCut: () => {}, roofOn: false })).toMatch(/aria-pressed="true"[^>]*>(?:(?!<\/button>).)*Inside/); // roof taken off another way
  expect(dock({ onCut: () => {} })).not.toContain("Cutaway");
  const open = dock({ onCut: () => {}, roofPresent: false });
  expect(open).toContain("Cutaway");
  expect(open).not.toContain("Inside");
  expect(viewer).not.toMatch(/Reset view|Full screen/);
});

test("tool labels never change; the state is aria-pressed", () => {
  const on = dock({ top: true, measuring: true });
  const off = dock({ roofOn: false });
  for (const label of [">Roof<", ">Top-down<", ">Measure<"]) expect([on, off].every((h) => h.includes(label))).toBe(true);
  expect(on).toContain('aria-pressed="true"');
  expect(off).toContain('aria-pressed="false"');
  expect(on).not.toMatch(/Exit walk|Roof: o|Perspective/);
  const walking = dock({ walking: true });
  expect(walking).toContain(">Exit walk<"); // the dock shrinks to Exit walk, View and More
  expect(walking).not.toContain(">Walk<");
});

test("a hint is visible text linked to its mark (hover and keyboard focus), not only a title", () => {
  const html = renderToStaticMarkup(<Hint text="What this does" />);
  const id = /aria-describedby="([^"]+)"/.exec(html)![1];
  expect(html).toContain(`id="${id}"`);
  expect(html).toContain("What this does");
  expect(html).toContain('tabindex="0"'); // reachable by keyboard
});

test("viewer toolbar offers OBJ and IFC export only when the model has an API source", () => {
  expect(dock()).not.toContain("Export");
  const html = dock({ exports: { obj: "/x/obj", ifc: "/x/ifc", csv: "/x/csv", glb: () => {} } });
  expect(html).toContain('href="/x/obj"');
  expect(html).toContain("Export IFC");
  expect(html).toContain("Export GLB");
  expect(html).toContain('href="/x/csv"');
});

test("walk is disabled with a plain reason when the model has no floor outline", () => {
  const html = dock({ walkBlocked: "Walking needs a floor outline; this model has none." });
  expect(html).toMatch(/<button[^>]*disabled=""[^>]*>(<svg.*?<\/svg>)?<span>Walk/); // the reason is a note over the dock (ModelViewer)
});

test("walk is disabled without any text while the model loads", () => {
  const html = dock({ walkWait: true });
  expect(html).toMatch(/<button[^>]*disabled=""[^>]*>(<svg.*?<\/svg>)?<span>Walk/);
  expect(html).not.toContain("Walking needs");
});

test("the long walk and furnishing notes sit behind the info button, not in the default view", () => {
  const html = dock({ staged: 3 });
  expect(html).not.toMatch(/Drag to look|staged by rule/);
  const notes = viewerNotes({ surroundings: true, staged: 3, skipped: 0, limited: 0, untrimmed: 0 });
  expect(notes.join(" ")).toMatch(/Drag to look.*staged by rule/);
  expect(viewerNotes({ surroundings: false, staged: 0, skipped: 0, limited: 0, untrimmed: 0 })).toHaveLength(1);
});

test("a closed menu counts as its button: the panels are hidden, the open state is not rendered", () => {
  expect(visibleControls('<div><button>Menu</button><div class="vp-panel" hidden=""><div><button>a</button></div><button>b</button></div></div><button>x</button>')).toBe(2);
});

test("the Scene menu has a labelled Quality row with the four presets", () => {
  const html = dock();
  expect(html).toMatch(/<span>Quality<\/span><select/);
  for (const q of ["Low", "Medium", "High", "Accuracy"]) expect(html).toContain(`>${q}<`);
  expect(dock({ quality: "accuracy" })).toContain("flat look");
});

test("the roof control is one radio group of four named styles with the current one checked", async () => {
  const { RoofPicker } = await import("./ParametersPanel");
  const html = renderToStaticMarkup(<RoofPicker label="Roof type" value="hip" disabled={false} onPick={() => {}} />);
  expect(html.match(/type="radio"/g)).toHaveLength(5);
  for (const n of ["Gable", "Hip", "Shed", "Flat with parapet", "Terrace"]) expect(html).toContain(`aria-label="${n}"`);
  expect(html.match(/checked=""/g)).toHaveLength(1);
  expect(html).toMatch(/value="hip"[^>]*checked=""|checked=""[^>]*value="hip"/);
});

test("an unknown roof value (dome) stays visible and checked, never an empty group", async () => {
  const { RoofPicker } = await import("./ParametersPanel");
  const html = renderToStaticMarkup(<RoofPicker label="Roof type" value="dome" disabled={false} onPick={() => {}} />);
  expect(html.match(/type="radio"/g)).toHaveLength(6);
  expect(html).toMatch(/aria-label="dome"[^>]*checked=""|checked=""[^>]*aria-label="dome"/);
});
