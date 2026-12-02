"use client";

import { useEffect, useRef, useState } from "react";
import { COMMANDS, filterCommands, keyHint, type CmdCtx, type Command } from "../../lib/commands";

/** Command palette as a native modal <dialog> (focus trapped, Esc closes, focus returns to the opener) with a
 *  combobox + listbox. Mount it only while open. */
export function CommandPalette({ ctx, onClose }: { ctx: CmdCtx; onClose: () => void }) {
  const ref = useRef<HTMLDialogElement>(null);
  const [query, setQuery] = useState("");
  const [index, setIndex] = useState(0);
  const [moved, setMoved] = useState(false); // an arrow key picked a row: only then may Enter run without a query
  const items = filterCommands(COMMANDS, ctx, query);
  const active = Math.min(index, Math.max(items.length - 1, 0));

  useEffect(() => {
    const d = ref.current;
    const opener = document.activeElement as HTMLElement | null;
    d?.showModal();
    return () => {
      d?.close();
      opener?.focus?.();
    };
  }, []);

  const run = (cmd: Command) => {
    onClose();
    cmd.run(ctx);
  };
  const onKeyDown = (e: React.KeyboardEvent) => {
    if (e.key === "ArrowDown" || e.key === "ArrowUp") {
      e.preventDefault();
      setMoved(true);
      if (items.length) setIndex((active + (e.key === "ArrowDown" ? 1 : items.length - 1)) % items.length);
    } else if (e.key === "Enter" && items[active]) {
      e.preventDefault();
      if (query.trim() || moved) run(items[active]);
    }
  };
  return (
    <dialog ref={ref} aria-label="Command palette" onClose={() => !ref.current?.open && onClose()}>
      <input
        role="combobox"
        aria-label="Search commands"
        aria-expanded="true"
        aria-controls="palette-list"
        aria-activedescendant={items[active] ? `palette-${items[active].id}` : undefined}
        aria-autocomplete="list"
        autoFocus
        value={query}
        onChange={(e) => {
          setQuery(e.target.value);
          setIndex(0);
          setMoved(false);
        }}
        onKeyDown={onKeyDown}
      />
      <ul role="listbox" id="palette-list" aria-label="Commands">
        {items.map((c, i) => (
          <li key={c.id} id={`palette-${c.id}`} role="option" aria-selected={i === active} onClick={() => run(c)} style={{ cursor: "pointer", fontWeight: i === active ? 600 : 400 }}>
            {c.group}: {c.title}
            {c.keybinding && <small> ({keyHint(c.keybinding)})</small>}
          </li>
        ))}
      </ul>
      {items.length === 0 && <p role="status">No matching commands.</p>}
    </dialog>
  );
}
