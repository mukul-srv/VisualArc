// Pure tab store for the workspace shell, plus the URL <-> tab mapping. No React, no storage access
// except through the strings that serialize/restore exchange.

export type TabKind = "welcome" | "project" | "plan" | "model" | "new" | "profile";
export type Tab = { key: string; kind: TabKind; title: string; href: string };
export type TabState = { tabs: Tab[]; active: string | null };

export const EMPTY: TabState = { tabs: [], active: null };
export const WELCOME_HREF = "/app";
export const tabsStorageKey = (userId: string) => `va.tabs.${userId}`;

const short = (id: string) => id.slice(0, 8);
const enc = encodeURIComponent;

/** Tab for an app URL, or null when the URL is not a tab (unknown path, malformed). */
export function tabFromUrl(pathname: string, search = ""): Tab | null {
  const parts = pathname.replace(/\/+$/, "").split("/").filter(Boolean);
  if (parts[0] !== "app") return null;
  const q = new URLSearchParams(search);
  const rest = parts.slice(1);
  if (rest.length === 0) return { key: "welcome", kind: "welcome", title: "Welcome", href: WELCOME_HREF };
  if (rest.length === 1 && rest[0] === "profile") return { key: "profile", kind: "profile", title: "Profile", href: "/app/profile" };
  if (rest.length === 1 && rest[0] === "new") {
    const project = q.get("project");
    return project
      ? { key: `new:${project}`, kind: "new", title: "Add floor", href: `/app/new?project=${enc(project)}` }
      : { key: "new", kind: "new", title: "New project", href: "/app/new" };
  }
  if (rest[0] !== "projects" || rest.length < 2) return null;
  let id: string;
  let floor: string | null = null;
  try {
    id = decodeURIComponent(rest[1]);
    if (rest[2] === "plan" && rest.length === 4) floor = decodeURIComponent(rest[3]);
  } catch {
    return null;
  }
  if (!id) return null;
  if (rest.length === 2) return { key: `project:${id}`, kind: "project", title: `Project ${short(id)}`, href: `/app/projects/${enc(id)}` };
  if (rest.length === 4 && rest[2] === "plan" && floor) {
    return { key: `plan:${id}:${floor}`, kind: "plan", title: `Plan ${short(id)}`, href: `/app/projects/${enc(id)}/plan/${enc(floor)}` };
  }
  if (rest.length === 3 && rest[2] === "model") {
    const f = q.get("floor");
    const v = q.get("version");
    const sp = new URLSearchParams();
    if (f) sp.set("floor", f);
    if (v) sp.set("version", v);
    const qs = sp.toString();
    return { key: `model:${id}:${f ?? ""}:${v ?? ""}`, kind: "model", title: `Model ${short(id)}`, href: `/app/projects/${enc(id)}/model${qs ? `?${qs}` : ""}` };
  }
  return null;
}

/** Add the tab if its key is new (dedupe by key), then activate it. */
export function openTab(s: TabState, tab: Tab): TabState {
  return { tabs: s.tabs.some((t) => t.key === tab.key) ? s.tabs : [...s.tabs, tab], active: tab.key };
}

export const activateTab = (s: TabState, key: string): TabState => (s.tabs.some((t) => t.key === key) ? { ...s, active: key } : s);

/** Remove a tab. Closing the active tab activates its right neighbour, else the left one, else none. */
export function closeTab(s: TabState, key: string): TabState {
  const i = s.tabs.findIndex((t) => t.key === key);
  if (i < 0) return s;
  const tabs = s.tabs.filter((t) => t.key !== key);
  if (s.active !== key) return { tabs, active: s.active };
  return { tabs, active: (tabs[i] ?? tabs[i - 1])?.key ?? null };
}

export const serialize = (s: TabState): string => JSON.stringify(s);

const KINDS: TabKind[] = ["welcome", "project", "plan", "model", "new", "profile"];
const isTab = (t: unknown): t is Tab => {
  const o = t as Tab;
  return !!o && typeof o.key === "string" && typeof o.title === "string" && typeof o.href === "string" && KINDS.includes(o.kind) && o.href.startsWith("/app");
};

/** Tolerant restore: bad JSON or shapes give an empty state; duplicates and an unknown active key are dropped. */
export function restore(raw: string | null): TabState {
  try {
    const o = JSON.parse(raw ?? "") as { tabs?: unknown; active?: unknown };
    if (!Array.isArray(o.tabs)) return EMPTY;
    const seen = new Set<string>();
    const tabs = o.tabs.filter(isTab).filter((t) => !seen.has(t.key) && !!seen.add(t.key));
    return { tabs, active: typeof o.active === "string" && seen.has(o.active) ? o.active : (tabs[0]?.key ?? null) };
  } catch {
    return EMPTY;
  }
}
