// Pure tab store for the workspace shell, plus the URL <-> tab mapping. No React, no storage access
// except through the strings that serialize/restore exchange.

export type TabKind = "welcome" | "project" | "plan" | "model" | "new" | "profile" | "keys";
export type Tab = { key: string; kind: TabKind; title: string; href: string; pinned?: boolean };
export type TabState = { tabs: Tab[]; active: string | null };

/** Sections of a project tab (the project page's own tabs). */
export const SECTIONS = ["floors", "parameters", "versions", "sharing"] as const;
export type Section = (typeof SECTIONS)[number];

export const EMPTY: TabState = { tabs: [], active: null };
export const WELCOME_HREF = "/app";
export const tabsStorageKey = (userId: string) => `va.tabs.${userId}`;

const short = (id: string) => id.slice(0, 8);
const enc = encodeURIComponent;

const enc0 = encodeURIComponent;
/** URL builders for opening tabs; `tabFromUrl` reads them back. */
export const hrefs = {
  welcome: WELCOME_HREF,
  newProject: "/app/new",
  profile: "/app/profile",
  keys: "/app/keys",
  project: (id: string, section?: Section) => `/app/projects/${enc0(id)}${section && section !== "floors" ? `?section=${section}` : ""}`,
  plan: (id: string, floor: string) => `/app/projects/${enc0(id)}/plan/${enc0(floor)}`,
  model: (id: string, floor?: string, version?: number) => {
    const sp = new URLSearchParams();
    if (floor) sp.set("floor", floor);
    if (version) sp.set("version", String(version));
    return `/app/projects/${enc0(id)}/model${sp.size ? `?${sp}` : ""}`;
  },
  generation: (gid: string) => `/app/models/${enc0(gid)}`,
  newFloor: (id: string) => `/app/new?project=${enc0(id)}`,
};

/** Tab for an app URL, or null when the URL is not a tab (unknown path, malformed). */
export function tabFromUrl(pathname: string, search = ""): Tab | null {
  const parts = pathname.replace(/\/+$/, "").split("/").filter(Boolean);
  if (parts[0] !== "app") return null;
  const q = new URLSearchParams(search);
  const rest = parts.slice(1);
  if (rest.length === 0) return { key: "welcome", kind: "welcome", title: "Welcome", href: WELCOME_HREF };
  if (rest.length === 1 && rest[0] === "profile") return { key: "profile", kind: "profile", title: "Profile", href: "/app/profile" };
  if (rest.length === 1 && rest[0] === "keys") return { key: "keys", kind: "keys", title: "Keyboard shortcuts", href: hrefs.keys };
  if (rest.length === 1 && rest[0] === "new") {
    const project = q.get("project");
    return project
      ? { key: `new:${project}`, kind: "new", title: "Add floor", href: `/app/new?project=${enc(project)}` }
      : { key: "new", kind: "new", title: "New project", href: "/app/new" };
  }
  if (rest[0] === "models" && rest.length === 2) {
    let g = "";
    try {
      g = decodeURIComponent(rest[1]);
    } catch {
      return null;
    }
    return g ? { key: `model:gen:${g}`, kind: "model", title: "Unsaved model", href: hrefs.generation(g) } : null;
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
  if (rest.length === 2) {
    const sec = q.get("section") as Section | null;
    return { key: `project:${id}`, kind: "project", title: `Project ${short(id)}`, href: hrefs.project(id, sec && SECTIONS.includes(sec) ? sec : undefined) };
  }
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

/** Add the tab if its key is new (dedupe by key), then activate it. An open tab keeps its place and its (possibly
 *  renamed) title and pin but takes the new href (opening a project at another section). */
export function openTab(s: TabState, tab: Tab): TabState {
  const have = s.tabs.some((t) => t.key === tab.key);
  return { tabs: have ? s.tabs.map((t) => (t.key === tab.key ? { ...t, ...tab, title: t.title } : t)) : [...s.tabs, tab], active: tab.key };
}

/** Pinned tabs always come first; order inside each group is kept. */
const pinnedFirst = (tabs: Tab[]): Tab[] => [...tabs.filter((t) => t.pinned), ...tabs.filter((t) => !t.pinned)];

/** Pin or unpin: a newly pinned tab goes last among the pinned, an unpinned one first among the rest.
 *  Same state object when nothing changes. */
export function setPinned(s: TabState, key: string, pinned: boolean): TabState {
  const t = s.tabs.find((x) => x.key === key);
  if (!t || !!t.pinned === pinned) return s;
  const rest: Tab = { ...t };
  delete rest.pinned;
  return { ...s, tabs: pinnedFirst(s.tabs.map((x) => (x === t ? (pinned ? { ...rest, pinned } : rest) : x))) };
}

/** Move a tab to `toIndex`, clamped to its own group (pinned or not). Same state object when nothing moves. */
export function reorder(s: TabState, key: string, toIndex: number): TabState {
  const from = s.tabs.findIndex((t) => t.key === key);
  if (from < 0) return s;
  const t = s.tabs[from];
  const pins = s.tabs.filter((x) => x.pinned).length;
  const to = Math.max(t.pinned ? 0 : pins, Math.min(toIndex, (t.pinned ? pins : s.tabs.length) - 1));
  if (to === from) return s;
  const tabs = s.tabs.filter((x) => x !== t);
  tabs.splice(to, 0, t);
  return { ...s, tabs };
}

/** Set a tab's title (project or floor name once known). Same state object when nothing changes. */
export function retitle(s: TabState, key: string, title: string): TabState {
  const t = s.tabs.find((x) => x.key === key);
  return !t || !title || t.title === title ? s : { ...s, tabs: s.tabs.map((x) => (x.key === key ? { ...x, title } : x)) };
}

/** The tab one step left/right of `key` (wrapping), or the first/last for "home"/"end"; the key itself when unknown. */
export function neighbour(s: TabState, key: string, to: "prev" | "next" | "first" | "last"): string {
  const n = s.tabs.length;
  const i = s.tabs.findIndex((t) => t.key === key);
  if (n === 0 || i < 0) return key;
  const j = to === "first" ? 0 : to === "last" ? n - 1 : (i + (to === "next" ? 1 : n - 1)) % n;
  return s.tabs[j].key;
}

/** The project a project, plan or model tab belongs to; null for any other tab (a standalone model has none). */
export function projectOfTab(t: Tab | undefined): string | null {
  const m = t && /^\/app\/projects\/([^/?]+)/.exec(t.href);
  if (!m) return null;
  try {
    return decodeURIComponent(m[1]);
  } catch {
    return null; // a restored tab can hold any href; a bad escape must not break the shell's render
  }
}

/** Keys of the tabs that belong to a project (its project, plan and model tabs), for closing them when it is deleted. */
export const keysOfProject = (s: TabState, id: string): string[] =>
  s.tabs.filter((t) => t.key === `project:${id}` || t.key.startsWith(`plan:${id}:`) || t.key.startsWith(`model:${id}:`) || t.key === `new:${id}`).map((t) => t.key);

export const activateTab = (s: TabState, key: string): TabState => (s.tabs.some((t) => t.key === key) ? { ...s, active: key } : s);

/** Remove a tab. Closing the active tab activates its right neighbour, else the left one, else none.
 *  The shell treats "none" as "open Welcome" (a workspace is never empty): that is a shell rule, not part of this store. */
export function closeTab(s: TabState, key: string): TabState {
  const i = s.tabs.findIndex((t) => t.key === key);
  if (i < 0) return s;
  const tabs = s.tabs.filter((t) => t.key !== key);
  if (s.active !== key) return { tabs, active: s.active };
  return { tabs, active: (tabs[i] ?? tabs[i - 1])?.key ?? null };
}

/** `closeTab`, but a workspace is never empty: closing the last tab leaves Welcome open and active. */
export function closeKeepingWelcome(s: TabState, key: string): TabState {
  const next = closeTab(s, key);
  return next.tabs.length > 0 ? next : openTab(EMPTY, tabFromUrl(WELCOME_HREF) as Tab);
}

/** Close every tab except `key` and the pinned ones. The active tab stays if it survives, else `key` takes over.
 *  Unsaved-changes confirmation is the caller's job. */
export function closeOthers(s: TabState, key: string): TabState {
  if (!s.tabs.some((t) => t.key === key)) return s;
  const tabs = s.tabs.filter((t) => t.key === key || t.pinned);
  if (tabs.length === s.tabs.length) return s;
  return { tabs, active: tabs.some((t) => t.key === s.active) ? s.active : key };
}

export const serialize = (s: TabState): string => JSON.stringify(s);

const KINDS: TabKind[] = ["welcome", "project", "plan", "model", "new", "profile", "keys"];
const isTab = (t: unknown): t is Tab => {
  const o = t as Tab;
  return !!o && typeof o.key === "string" && typeof o.title === "string" && typeof o.href === "string" && KINDS.includes(o.kind) && o.href.startsWith("/app");
};

/** Tolerant restore: bad JSON or shapes give an empty state; duplicates and an unknown active key are dropped,
 *  a `pinned` that is not `true` is removed (state saved before pinning has none) and pinned tabs move to the front. */
export function restore(raw: string | null): TabState {
  try {
    const o = JSON.parse(raw ?? "") as { tabs?: unknown; active?: unknown };
    if (!Array.isArray(o.tabs)) return EMPTY;
    const seen = new Set<string>();
    const tabs = o.tabs.filter(isTab).filter((t) => !seen.has(t.key) && !!seen.add(t.key));
    const clean = tabs.map(({ pinned, ...t }): Tab => (pinned === true ? { ...t, pinned } : t));
    const sorted = pinnedFirst(clean);
    return { tabs: sorted, active: typeof o.active === "string" && seen.has(o.active) ? o.active : (sorted[0]?.key ?? null) };
  } catch {
    return EMPTY;
  }
}
