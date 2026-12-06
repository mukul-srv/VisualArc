"use client";

import { useEffect, useRef, useState } from "react";
import { leaveDialog } from "../../lib/leave-dialog";
import { filterCommands, keyHint, type CmdCtx } from "../../lib/commands";
import { listProjects, type ProjectSummary } from "../../lib/projects";
import { searchGaps, searchHits, SESSION_ENDED, type ProjectIndex, type SearchIndex } from "../../lib/search";

type Item = { id: string; label: string; hint?: string; run: () => void };
const MAX = 50;

/** Command palette as a native modal <dialog> (focus trapped, Esc closes, focus returns to the opener) with a
 *  combobox + listbox. With `search` it also finds projects, floors and rooms. Mount it only while open. */
export function CommandPalette({ ctx, search, onClose }: { ctx: CmdCtx; search: SearchIndex | null; onClose: () => void }) {
  const ref = useRef<HTMLDialogElement>(null);
  const [query, setQuery] = useState("");
  const [picked, setPicked] = useState<string | null>(null); // by id: results arriving later must not move the choice
  const [projects, setProjects] = useState<ProjectSummary[] | null>(null);
  const [listError, setListError] = useState<string | null>(null);
  const [index, setIndex] = useState<Record<string, ProjectIndex>>({});
  const [done, setDone] = useState(false);
  const typed = query.trim() !== "";

  useEffect(() => {
    if (!search) return;
    let live = true;
    listProjects().then((r) => {
      if (!live) return;
      if (r.ok) setProjects(r.items);
      else setListError(r.kind === "unauthorized" ? SESSION_ENDED : r.message);
    });
    return () => {
      live = false;
    };
  }, [search]);
  // floors and rooms are read only once something is typed; results are filtered at render, so a late answer cannot show for an old query
  useEffect(() => {
    if (!search || !projects || !typed) return;
    let live = true;
    // eslint-disable-next-line react-hooks/set-state-in-effect -- a new run is not finished yet
    setDone(false);
    search.fill(projects, (id, data) => setIndex((i) => ({ ...i, [id]: data })), () => live).then(() => live && setDone(true));
    return () => {
      live = false;
    };
  }, [search, projects, typed]);

  const commands: Item[] = filterCommands(ctx.commands, ctx, query).map((c) => ({ id: c.id, label: `${c.group}: ${c.title}`, hint: c.keybinding ? keyHint(c.keybinding) : undefined, run: () => c.run(ctx) }));
  const found: Item[] = search ? searchHits(projects ?? [], index, query).map((h) => ({ id: h.id, label: h.label, run: () => ctx.go(h.href) })) : [];
  // search lists results first; an empty search box shows the projects only
  const all = search ? [...found, ...(typed ? commands : [])] : commands;
  const items = all.slice(0, MAX);
  const active = Math.max(items.findIndex((i) => i.id === picked), 0);
  const loading = !!search && !listError && (!projects || (typed && !done));
  const gaps = search && projects && !loading ? searchGaps(projects, index) : null;

  useEffect(() => {
    const d = ref.current;
    const opener = document.activeElement as HTMLElement | null;
    d?.showModal();
    return () => {
      d?.close();
      leaveDialog(d);
      opener?.focus?.();
    };
  }, []);

  const run = (item: Item) => {
    onClose();
    item.run();
  };
  const onKeyDown = (e: React.KeyboardEvent) => {
    if (e.key === "ArrowDown" || e.key === "ArrowUp") {
      e.preventDefault();
      if (!items.length) return;
      const next = items[(active + (e.key === "ArrowDown" ? 1 : items.length - 1)) % items.length];
      setPicked(next.id);
      document.getElementById(`palette-${next.id}`)?.scrollIntoView({ block: "nearest" });
    } else if (e.key === "Enter" && items[active]) {
      e.preventDefault();
      if (typed || picked) run(items[active]); // without a query, only a row picked with the arrows runs
    }
  };
  return (
    <dialog className="palette" ref={ref} aria-label={search ? "Search" : "Command palette"} onClose={() => !ref.current?.open && onClose()}>
      <input
        role="combobox"
        aria-label={search ? "Search projects, floors, rooms and commands" : "Search commands"}
        aria-expanded="true"
        aria-controls="palette-list"
        aria-activedescendant={items[active] ? `palette-${items[active].id}` : undefined}
        aria-autocomplete="list"
        autoFocus
        value={query}
        onChange={(e) => {
          setQuery(e.target.value);
          setPicked(null);
        }}
        onKeyDown={onKeyDown}
      />
      <ul role="listbox" id="palette-list" aria-label={search ? "Results" : "Commands"} style={{ maxHeight: "60vh", overflowY: "auto", overflowWrap: "anywhere" }}>
        {items.map((it, i) => (
          <li key={it.id} id={`palette-${it.id}`} role="option" aria-selected={i === active} onClick={() => run(it)} style={{ cursor: "pointer", fontWeight: i === active ? 600 : 400 }}>
            {it.label}
            {it.hint && <small> ({it.hint})</small>}
          </li>
        ))}
      </ul>
      {all.length > MAX && <p role="status">Showing the first {MAX} of {all.length}. Type more to narrow.</p>}
      {listError && <p role="alert">Could not search projects. {listError}</p>}
      {gaps && <p role="alert">{gaps}</p>}
      {loading && <p role="status">{typed ? "Searching floors and rooms…" : "Loading projects…"}</p>}
      {!loading && items.length === 0 && <p role="status">{search ? "No matches." : "No matching commands."}</p>}
    </dialog>
  );
}
