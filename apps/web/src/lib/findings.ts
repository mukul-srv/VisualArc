import {
  EDIT, addWallOp, atF, axisOf, frameOf, hitTest, isNoop, nextId, removeOpeningOp, setOpeningOp, toS, toV, wallRef,
  type EditModel, type EditOp, type Kind, type Pt,
} from "./plan-edit";

// The drawing check: its status everywhere, and in the plan editor the findings with the answers that fit each one.
export type CheckState = { status: "checked" | "to_check" | "not_checked"; open: number; confirmed: number };
export type Finding = { code: string; message: string; position: Pt | null; handles: string[]; confirmed_by: string | null };
export type Answer = { label: string; ops: EditOp[] };
type Segment = { p: [number, number, number, number]; handle?: string };

const NOT_CHECKED: CheckState = { status: "not_checked", open: 0, confirmed: 0 };
const isCount = (n: unknown): n is number => Number.isInteger(n) && (n as number) >= 0;

/** Validate an untrusted status. Anything missing, unreadable or inconsistent is "not checked", never "checked". */
export function parseCheck(x: unknown): CheckState {
  const c = x as CheckState | null | undefined;
  if (!c || !["checked", "to_check"].includes(c.status) || !isCount(c.open) || !isCount(c.confirmed) || (c.status === "checked") !== (c.open === 0)) return NOT_CHECKED;
  return { status: c.status, open: c.open, confirmed: c.confirmed };
}

/** The status of a model outside a project, from its canonical JSON: nothing can be answered there. */
export function canonicalCheck(canon: unknown): CheckState {
  const c = (canon as { check?: { status?: unknown; findings?: unknown } } | null)?.check;
  return parseCheck({ status: c?.status, open: Array.isArray(c?.findings) ? c.findings.length : null, confirmed: 0 });
}

export const checkLabel = (c: CheckState) => (c.status === "checked" ? "Checked" : c.status === "to_check" ? `${c.open} to check` : "Not checked");

export const ignoreOp = (id: string, f: Finding): EditOp => ({ op: "ignore_finding", id, code: f.code, message: f.message, position: f.position, handles: f.handles });

const WALL_MM = { min: EDIT.minWallMm, max: 600 }; // max mirrors the server's thickest wall

/** The band between two drawn parallel lines: its centreline and thickness as drawn. Null when the lines are anything else. */
export function bandOf(segments: Segment[]): { start: Pt; end: Pt; thickness: number } | null {
  const lines = segments.map((s): [Pt, Pt] => [[s.p[0], s.p[1]], [s.p[2], s.p[3]]]).filter(([a, b]) => Math.hypot(b[0] - a[0], b[1] - a[1]) > EDIT.tolMm);
  if (lines.length < 2) return null;
  const [a, b] = lines.reduce((x, y) => (Math.hypot(y[1][0] - y[0][0], y[1][1] - y[0][1]) > Math.hypot(x[1][0] - x[0][0], x[1][1] - x[0][1]) ? y : x), lines[0]);
  const f = frameOf(a, b);
  const vs = lines.flat().map((p) => toV(f, p));
  const [lo, hi] = [Math.min(...vs), Math.max(...vs)];
  if (hi - lo < WALL_MM.min || hi - lo > WALL_MM.max) return null;
  const side = (v: number) => {
    const on = lines.filter((l) => l.every((p) => Math.abs(toV(f, p) - v) <= EDIT.tolMm)).flat().map((p) => toS(f, p));
    return on.length ? [Math.min(...on), Math.max(...on)] : null;
  };
  const [p, q] = [side(lo), side(hi)];
  if (!p || !q || lines.flat().some((x) => ![lo, hi].some((v) => Math.abs(toV(f, x) - v) <= EDIT.tolMm))) return null;
  // both sides must be drawn over the same length: anything else would be a guess at where the wall ends
  if (Math.abs(p[0] - q[0]) > EDIT.tolMm || Math.abs(p[1] - q[1]) > EDIT.tolMm || p[1] - p[0] < hi - lo) return null;
  const v = (lo + hi) / 2;
  return { start: atF(f, p[0], v), end: atF(f, p[1], v), thickness: hi - lo };
}

/** Lower coordinate first, as the server writes a span; the tolerance keeps float noise from turning it round. */
const ordered = (a: Pt, b: Pt): [Pt, Pt] => ((Math.abs(a[1] - b[1]) > 1e-6 ? a[1] < b[1] : a[0] <= b[0]) ? [a, b] : [b, a]);

const KINDS: [Kind, string][] = [["door", "Door"], ["window", "Window"], ["opening", "Opening"]];

/** The answers that fit a finding, besides ignoring it. Only what the drawing or the model gives exactly: no guessed sizes. */
export function answersFor(f: Finding, m: EditModel, segments: Segment[], ops: { id: string }[]): Answer[] {
  const id = nextId(ops);
  const hit = f.position && hitTest(m, f.position, EDIT.tolMm);
  const o = hit?.kind === "opening" ? m.openings.find((x) => x.id === hit.id) : undefined;
  if (o) {
    return [{ label: "Wall", ops: [removeOpeningOp(id, o)] }, ...KINDS.filter(([k]) => k !== o.kind).map(([kind, label]) => ({ label, ops: [setOpeningOp(id, o, { kind })] }))];
  }
  const band = bandOf(segments.filter((s) => s.handle && f.handles.includes(s.handle)));
  if (!band) return [];
  for (const w of m.walls) {
    if (Math.hypot(w.end[0] - w.start[0], w.end[1] - w.start[1]) <= EDIT.tolMm) continue;
    const g = frameOf(w.start, w.end);
    const ends = [band.start, band.end];
    if (ends.some((p) => Math.abs(toV(g, p)) > w.thickness / 2 + EDIT.tolMm || toS(g, p) < -EDIT.tolMm || toS(g, p) > g.len + EDIT.tolMm)) continue;
    const [s0, s1] = ends.map((p) => Math.min(Math.max(toS(g, p), 0), g.len)).sort((x, y) => x - y);
    if (s1 - s0 < EDIT.minOpeningMm) return [];
    const taken = m.openings.some((x) => x.wall_id === w.id && Math.min(toS(g, x.start), toS(g, x.end)) < s1 - EDIT.tolMm && Math.max(toS(g, x.start), toS(g, x.end)) > s0 + EDIT.tolMm);
    if (taken) return [];
    const [start, end] = ordered(atF(g, s0), atF(g, s1));
    return KINDS.map(([kind, label]) => ({ label, ops: [{ op: "add_opening" as const, id, wall: wallRef(w), kind, start, end }] }));
  }
  const [start, end] = axisOf(band.start, band.end) ? ordered(band.start, band.end) : [band.start, band.end];
  const wall = addWallOp(id, start, end, band.thickness);
  return wall && !isNoop(wall) ? [{ label: "Wall", ops: [wall] }] : [];
}
