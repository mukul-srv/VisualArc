// Search over projects, floors and room names (no React). Floors come from each project's manifest and rooms from
// the canonical JSON of each floor; both are read only when a search needs them and kept per project.
import { API_BASE, canonicalUrl, getProject, glbUrl, send, type Result } from "./api";
import { parseManifest, sortFloors } from "./project";
import type { ProjectSummary } from "./projects";
import { hrefs } from "./tabs";

export type FloorRooms = { id: string; name: string; rooms: { id: string; name: string }[] | null }; // null: rooms not read
export type ProjectIndex = { floors: FloorRooms[]; error?: string };
export type Hit = { id: string; label: string; href: string };

export const SESSION_ENDED = "Your session has ended. Sign in again.";

type Fetch = typeof fetch;
type Loaded = ProjectIndex & { status?: number; retry?: boolean };
const final = (status: number) => status === 403 || status === 404; // asking again would not help
const why = (status: number, message: string) => (status === 401 ? SESSION_ENDED : message);

async function read<T>(call: (f: Fetch) => Promise<Result<T>>, f: Fetch) {
  let status = 0; // `send` drops it, and 401 and 429 must stop the whole search
  const r = await call(async (...args) => {
    const res = await f(...args);
    status = res.status;
    return res;
  });
  return { r, status };
}

async function load(id: string, f: Fetch): Promise<Loaded> {
  const { r, status } = await read((g) => getProject(id, g), f);
  const m = r.ok ? parseManifest(r.manifest) : null;
  if (!m) return { floors: [], status, retry: !final(status), error: r.ok ? "Malformed project." : why(status, r.message) };
  const out: Loaded = { floors: sortFloors(m.floors).map((x) => ({ id: x.id, name: x.name, rooms: null })) };
  for (const floor of sortFloors(m.floors)) {
    const c = await read(
      (g) =>
        send<{ canonical: { buildings?: { floors?: { rooms?: { id: string; name: string }[] }[] }[] } }>(async () => {
          const res = await g(`${API_BASE}${canonicalUrl(glbUrl(floor.generation_id))}`, { credentials: "include" });
          return res.ok ? new Response(JSON.stringify({ canonical: await res.json() })) : res;
        }),
      f,
    );
    if (!c.r.ok) {
      out.error = why(c.status, c.r.message);
      out.retry ||= !final(c.status);
      out.status = c.status;
      if (c.status === 401 || c.status === 429) break;
      continue;
    }
    const rooms = c.r.canonical.buildings?.[0]?.floors?.[0]?.rooms ?? [];
    out.floors.find((x) => x.id === floor.id)!.rooms = rooms.filter((x) => typeof x?.name === "string");
  }
  return out;
}

/** One per signed-in workspace (never module-wide), so another user cannot see what this one loaded. */
export function createSearchIndex(f?: Fetch) {
  let cache = new Map<string, { stamp: string; data: ProjectIndex }>();
  return {
    clear: () => {
      cache = new Map(); // loads still in flight write to the old map
    },
    /** Reads the projects one by one, reporting after each. 403/404 are cached with their gap; other failures are retried. */
    async fill(projects: ProjectSummary[], onProject: (id: string, data: ProjectIndex) => void, alive: () => boolean = () => true) {
      const into = cache;
      for (const p of projects) {
        if (!alive()) return;
        const hit = into.get(p.id);
        if (hit && hit.stamp === p.updated_at) {
          onProject(p.id, hit.data);
          continue;
        }
        const { status, retry, ...data } = await load(p.id, f ?? fetch);
        if (!retry) into.set(p.id, { stamp: p.updated_at, data });
        if (!alive()) return;
        onProject(p.id, data);
        if (status === 401 || status === 429) return; // signed out or rate limited: stop asking
      }
    },
  };
}
export type SearchIndex = ReturnType<typeof createSearchIndex>;

/** Projects, then floors, then rooms whose own and parent names contain every word. An empty query lists the projects. */
export function searchHits(projects: ProjectSummary[], index: Record<string, ProjectIndex>, query: string): Hit[] {
  const words = query.toLowerCase().split(/\s+/).filter(Boolean);
  const match = (text: string) => words.every((w) => text.toLowerCase().includes(w));
  const out: Hit[] = projects.filter((p) => match(p.name)).map((p) => ({ id: `p:${p.id}`, label: `Project: ${p.name}`, href: hrefs.project(p.id) }));
  if (!words.length) return out;
  const rooms: Hit[] = [];
  for (const p of projects)
    for (const f of index[p.id]?.floors ?? []) {
      const href = hrefs.model(p.id, f.id);
      if (match(`${f.name} ${p.name}`)) out.push({ id: `f:${p.id}:${f.id}`, label: `Floor: ${f.name} (${p.name}), 3D model`, href });
      for (const r of f.rooms ?? [])
        if (match(`${r.name} ${f.name} ${p.name}`)) rooms.push({ id: `r:${p.id}:${f.id}:${r.id}`, label: `Room: ${r.name} (${p.name}, ${f.name}), opens the floor's 3D model`, href });
    }
  return [...out, ...rooms];
}

/** What the results leave out, in words; null when everything was read. */
export function searchGaps(projects: ProjectSummary[], index: Record<string, ProjectIndex>): string | null {
  const failed = projects.filter((p) => index[p.id]?.error);
  if (!failed.length) return null;
  const errors = failed.map((p) => index[p.id].error);
  const unread = projects.filter((p) => !index[p.id]).length;
  const skipped = unread ? ` Not searched: ${unread}.` : "";
  return `Results are incomplete: ${failed.length} of ${projects.length} projects could not be fully searched (${errors.includes(SESSION_ENDED) ? SESSION_ENDED : errors[0]}).${skipped}`;
}
