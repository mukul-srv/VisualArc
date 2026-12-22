import { useEffect, useState, type ReactNode } from "react";
import { listProjects, type ProjectSummary } from "../lib/projects";
import { existingProjectId } from "../lib/upload-intake";
import { isGenerationId, type Preflight, type Presets } from "../lib/api";
import { BUILDING_TYPES, UNITS, unitsDoubtful, type FormValues } from "../lib/params";
import { suggestedUnit } from "../lib/scale";
import { bboxSize, type SplitRow } from "../lib/split";
import { HELP } from "../lib/help";
import { Hint } from "./Hint";

import type { ProjectTarget } from "../lib/upload-state";
export type { ProjectTarget };

type Props = {
  pre: Preflight;
  form: FormValues;
  setForm: (f: FormValues) => void;
  presets: Presets | null; // from the backend; null = not loaded, so no placeholder numbers
  rows: SplitRow[];
  setRow: (i: number, patch: Partial<SplitRow>) => void;
  projectName: string;
  setProjectName: (s: string) => void;
  proj: ProjectTarget;
  setProj: (p: ProjectTarget) => void;
  errors: string[];
  extra?: ReactNode; // more options owned by the page (layer conventions)
  reviewed?: boolean; // a fresh review exists: the same button shows it again
  onShowReview?: () => void;
  addingTo?: boolean; // /new?project=: the target is fixed, so the floor fields come first and the id is not shown
  disabled: boolean;
  onSubmit: () => void;
};

/** Pick one of your projects, or "New project…" and type its name. The target keeps its old meaning: an id, or a new name. */
function ProjectPicker({ proj, setProj }: { proj: ProjectTarget; setProj: (p: ProjectTarget) => void }) {
  const [items, setItems] = useState<ProjectSummary[]>([]);
  useEffect(() => {
    void listProjects().then((r) => r.ok && setItems(r.items.filter((i) => (i.role ?? "owner") !== "viewer")));
  }, []);
  const id = existingProjectId(proj.target);
  return (
    <>
      <label style={block}>
        Project{" "}
        <select value={id} onChange={(e) => setProj({ ...proj, target: e.target.value })}>
          <option value="">New project…</option>
          {id && !items.some((i) => i.id === id) && <option value={id}>This project</option>}
          {items.map((i) => <option key={i.id} value={i.id}>{i.name}</option>)}
        </select>
      </label>
      {!id && (
        <label style={block}>
          New project name <input value={proj.target} maxLength={100} onChange={(e) => setProj({ ...proj, target: e.target.value })} />
        </label>
      )}
    </>
  );
}

const block = { display: "block", margin: "6px 0" } as const;

/** Essentials always visible; every expert control sits under a collapsed "Advanced settings".
 *  Empty advanced fields are omitted from the request and filled (and tagged) by the backend. */
export function UploadForm(p: Props) {
  const { pre, form, setForm, presets, rows, setRow } = p;
  const splitting = (pre.floor_candidates?.length ?? 0) >= 2;
  const preset = presets?.[form.buildingType];
  const step = preset?.floor_to_floor;
  const field = (k: keyof Omit<FormValues, "buildingType" | "units">, label: string, key: keyof NonNullable<typeof preset>) => (
    <label style={block}>
      {label}{" "}
      <input
        id={`f-${k}`}
        value={form[k]}
        inputMode="decimal"
        placeholder={preset ? `default ${preset[key]}` : undefined}
        onChange={(e) => setForm({ ...form, [k]: e.target.value })}
      />
    </label>
  );
  // "Floor name is required." only comes from onGenerate (single floor); the split path (onSplit) never asks for it, so
  // hiding the floor fields when splitting cannot hide this error.
  const nameError = p.errors.find((e) => e.startsWith("Floor name is required"));
  const listErrors = p.errors.filter((e) => e !== nameError);
  const floorFields = (
    <>
      <label style={block}>
        Floor name{" "}
        <input value={p.proj.floorName} aria-invalid={nameError ? true : undefined} aria-describedby={nameError ? "floor-name-error" : undefined} onChange={(e) => p.setProj({ ...p.proj, floorName: e.target.value })} />
        {nameError && <span id="floor-name-error" role="alert"> {nameError}</span>}
      </label>
      <label style={block}>
        Floor elevation (mm){" "}
        <input inputMode="decimal" value={p.proj.elevation} placeholder={step === undefined ? undefined : isGenerationId(p.proj.target.trim()) ? `default highest floor + ${step}` : "default 0"} onChange={(e) => p.setProj({ ...p.proj, elevation: e.target.value })} /> unique per project
      </label>
    </>
  );
  const needsUnit = pre.needs.includes("units");
  const unitRead = pre.issues.some((i) => i.code === "units_inferred");
  const unitTip = suggestedUnit(pre.issues);
  const kept = rows.filter((r) => !r.exclude);

  return (
    <>
      {(needsUnit || unitsDoubtful(pre)) && (
        <>
        <label style={block}>
          {needsUnit
            ? "What unit was this drawing made in?"
            : unitRead
            ? "The drawing names no unit, so it was worked out from its dimensions. If you know another one is right, choose it:"
            : "The drawing's size looks wrong for the units in its header. If you know the real unit, choose it (it replaces the header):"}{" "}
          <select id="f-units" value={form.units} onChange={(e) => setForm({ ...form, units: e.target.value, scaleRatio: "" })}>
            <option value="">{needsUnit ? "select (required)" : unitRead ? "keep the unit worked out" : "keep the header's units"}</option>
            {UNITS.map((u) => (
              <option key={u}>{u}</option>
            ))}
          </select>
        </label>
        {unitTip && form.units !== unitTip && (
          <button type="button" data-size="s" onClick={() => setForm({ ...form, units: unitTip, scaleRatio: "" })}>Use {unitTip}</button>
        )}
        </>
      )}
      {splitting && (
        <>
          <h2>Floors found in this drawing<Hint text="Choose the floors to build and name them. Excluded floors are reported as not reconstructed." /></h2>
          <label style={block}>
            Project name <input value={p.projectName} onChange={(e) => p.setProjectName(e.target.value)} />
          </label>
          <table>
            <thead>
              <tr>
                <th>Key</th><th>Size (mm)</th><th>Build</th><th>Name</th>
              </tr>
            </thead>
            <tbody>
              {rows.map((r, i) => {
                const s = bboxSize(pre.floor_candidates![i]);
                return (
                  <tr key={r.key}>
                    <td>{r.key}</td>
                    <td>{s.width.toFixed(0)} x {s.height.toFixed(0)}</td>
                    <td><input type="checkbox" aria-label={`Build ${r.key}`} checked={!r.exclude} onChange={(e) => setRow(i, { exclude: !e.target.checked })} /></td>
                    <td><input aria-label={`Name ${r.key}`} value={r.name} disabled={r.exclude} onChange={(e) => setRow(i, { name: e.target.value })} /></td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </>
      )}
      {p.addingTo && !splitting && floorFields}
      <details style={{ margin: "12px 0" }}>
        <summary title={HELP.advancedUpload}>More options</summary>
        <fieldset style={{ border: "none", padding: 0, margin: "8px 0" }}>
          <legend>Building type<Hint text={HELP.buildingType} /></legend>
          {BUILDING_TYPES.map((t) => (
            <label key={t} style={{ marginRight: 16, textTransform: "capitalize" }}>
              <input type="radio" name="building-type" value={t} checked={form.buildingType === t} onChange={() => setForm({ ...form, buildingType: t })} /> {t}
            </label>
          ))}
        </fieldset>
        {p.extra}
        <p><Hint text="Leave a size empty to use the typical value shown; every typical value is reported as assumed in the result." /></p>
        {field("wallHeight", "Wall height (mm)", "wall_height")}
        {field("ceilingHeight", "Ceiling height (mm)", "ceiling_height")}
        {field("doorHeight", "Door height (mm)", "door_height")}
        {field("windowHeight", "Window height (mm)", "window_height")}
        {field("windowSill", "Window sill (mm)", "window_sill")}
        {splitting && (
          <>
            <h3>Per-floor placement<Hint text="Offsets (mm) start from the floor&apos;s lower-left corner and are proposed until you confirm them." /></h3>
            <table>
              <thead>
                <tr>
                  <th>Key</th><th>Elevation (mm)</th><th>Offset X (mm)</th><th>Offset Y (mm)</th>
                </tr>
              </thead>
              <tbody>
                {rows.map((r, i) => (
                  <tr key={r.key}>
                    <td>{r.key}</td>
                    <td><input aria-label={`Elevation ${r.key}`} inputMode="decimal" value={r.elevation} disabled={r.exclude} placeholder={r.exclude || step === undefined ? undefined : `default ${kept.indexOf(r) * step}`} onChange={(e) => setRow(i, { elevation: e.target.value })} /></td>
                    <td><input aria-label={`Offset X ${r.key}`} inputMode="decimal" value={r.offsetX} disabled={r.exclude} onChange={(e) => setRow(i, { offsetX: e.target.value })} /> proposed</td>
                    <td><input aria-label={`Offset Y ${r.key}`} inputMode="decimal" value={r.offsetY} disabled={r.exclude} onChange={(e) => setRow(i, { offsetY: e.target.value })} /> proposed</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </>
        )}
        {!splitting && !p.addingTo && (
          <>
            <label style={block}>
              <input type="checkbox" checked={p.proj.on} onChange={(e) => p.setProj({ ...p.proj, on: e.target.checked })} /> Add to a project (multi-floor)
            </label>
            <Hint text="Needed to share, keep versions or edit floors later; without it the model stays standalone." />
            {p.proj.on && (
              <>
                <ProjectPicker proj={p.proj} setProj={p.setProj} />
                {floorFields}
              </>
            )}
          </>
        )}
      </details>
      {listErrors.length > 0 && (
        <ul role="alert" className="error-text">
          {listErrors.map((e) => (
            <li key={e}>{e}</li>
          ))}
        </ul>
      )}
      <button type="button" id="check-plan" disabled={p.disabled} data-variant="primary" onClick={p.reviewed && p.onShowReview ? p.onShowReview : p.onSubmit}>
        {p.reviewed ? "Show review" : "Check my plan"}
      </button>
    </>
  );
}
