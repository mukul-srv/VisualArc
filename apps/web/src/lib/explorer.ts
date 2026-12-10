// Pure logic of the Explorer tree: which rows are visible and what a key press does. No React.
import { hrefs } from "./tabs";
import { can, sortFloors, type Floor, type Role } from "./project";
import type { ProjectSummary, RecentGeneration } from "./projects";

export type FloorsState = Floor[] | "loading" | "error";
export type ExplorerData = { projects: ProjectSummary[] | null; floors: Record<string, FloorsState>; unsaved: RecentGeneration[] };
export type Row = {
  id: string;
  label: string;
  level: number; // 1-based, as aria-level
  parent: string | null;
  expandable: boolean;
  expanded: boolean;
  href?: string; // what activating the row opens
  project?: string; // the project the row belongs to (row actions follow it)
  generation?: string; // an unsaved model's generation id (it can be saved as a project)
  posinset: number;
  setsize: number;
};

export const PROJECTS = "g:projects";
export const UNSAVED = "g:unsaved";
export const INITIAL_EXPANDED = [PROJECTS, UNSAVED];
const SECTION_LABEL = { parameters: "Parameters", versions: "Versions", sharing: "Sharing" } as const;

type Draft = Omit<Row, "posinset" | "setsize" | "expanded"> & { children?: Draft[] };

function tree(d: ExplorerData): Draft[] {
  const projects: Draft[] = (d.projects ?? []).map((p) => {
    const id = `p:${p.id}`;
    const { edit, manage } = can((p.role ?? "viewer") as Role);
    const fl = d.floors[p.id];
    const kids: Draft[] = [];
    const leaf = (key: string, label: string, href?: string): Draft => ({ id: `${key}:${p.id}`, label, level: 3, parent: id, expandable: false, href, project: p.id });
    if (fl === undefined || fl === "loading") kids.push(leaf("loading", "Loading floors…"));
    else if (fl === "error") kids.push(leaf("error", "Could not load floors"));
    else {
      for (const f of sortFloors(fl)) {
        const fid = `f:${p.id}:${f.id}`;
        const sub = (key: string, label: string, href: string): Draft => ({ id: `${key}:${p.id}:${f.id}`, label, level: 4, parent: fid, expandable: false, href, project: p.id });
        kids.push({
          id: fid, label: f.name, level: 3, parent: id, expandable: true, project: p.id,
          children: [...(edit ? [sub("plan", "2D plan", hrefs.plan(p.id, f.id))] : []), sub("model", "3D model", hrefs.model(p.id, f.id))],
        });
      }
      if (fl.length === 0) kids.push(leaf("nofloors", "No floors yet"));
    }
    kids.push(leaf("sec-parameters", SECTION_LABEL.parameters, hrefs.project(p.id, "parameters")), leaf("sec-versions", SECTION_LABEL.versions, hrefs.project(p.id, "versions")));
    if (manage) kids.push(leaf("sec-sharing", SECTION_LABEL.sharing, hrefs.project(p.id, "sharing")));
    return { id, label: p.name, level: 2, parent: PROJECTS, expandable: true, href: hrefs.project(p.id), project: p.id, children: kids };
  });
  if (d.projects === null) projects.push({ id: "loading:projects", label: "Loading…", level: 2, parent: PROJECTS, expandable: false });
  else if (projects.length === 0) projects.push({ id: "none:projects", label: "No projects yet", level: 2, parent: PROJECTS, expandable: false });
  const unsaved: Draft[] = d.unsaved.filter((g) => !g.project_id).map((g) => ({
    id: `u:${g.generation_id}`, label: g.name ?? `Model ${g.generation_id.slice(0, 8)}`, level: 2, parent: UNSAVED, expandable: false, href: hrefs.generation(g.generation_id), generation: g.generation_id,
  }));
  if (unsaved.length === 0) unsaved.push({ id: "none:unsaved", label: "None", level: 2, parent: UNSAVED, expandable: false });
  return [
    { id: PROJECTS, label: "Projects", level: 1, parent: null, expandable: true, children: projects },
    { id: UNSAVED, label: "Unsaved models", level: 1, parent: null, expandable: true, children: unsaved },
  ];
}

/** The visible rows, in order; children of a collapsed row are left out. */
export function buildRows(d: ExplorerData, expanded: ReadonlySet<string>): Row[] {
  const out: Row[] = [];
  const walk = (nodes: Draft[]) =>
    nodes.forEach((n, i) => {
      const open = n.expandable && expanded.has(n.id);
      const { children, ...row } = n;
      out.push({ ...row, expanded: open, posinset: i + 1, setsize: nodes.length });
      if (open && children) walk(children);
    });
  walk(tree(d));
  return out;
}

export type Action = { type: "focus" | "expand" | "collapse" | "activate"; id: string };

/** What a key does on the focused row (WAI-ARIA tree pattern); null for keys the tree ignores. */
export function keyAction(rows: Row[], id: string, key: string): Action | null {
  const i = rows.findIndex((r) => r.id === id);
  if (i < 0) return null;
  const r = rows[i];
  switch (key) {
    case "ArrowDown": return i + 1 < rows.length ? { type: "focus", id: rows[i + 1].id } : null;
    case "ArrowUp": return i > 0 ? { type: "focus", id: rows[i - 1].id } : null;
    case "Home": return { type: "focus", id: rows[0].id };
    case "End": return { type: "focus", id: rows[rows.length - 1].id };
    case "ArrowRight":
      if (!r.expandable) return null;
      return r.expanded ? (rows[i + 1]?.parent === r.id ? { type: "focus", id: rows[i + 1].id } : null) : { type: "expand", id };
    case "ArrowLeft":
      if (r.expandable && r.expanded) return { type: "collapse", id };
      return r.parent ? { type: "focus", id: r.parent } : null;
    case "Enter":
    case " ":
      return { type: "activate", id };
    default: return null;
  }
}
