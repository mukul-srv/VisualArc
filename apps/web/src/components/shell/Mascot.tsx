"use client";

import { useEffect, useRef, useState } from "react";
import { COMMANDS, filterCommands, type CmdCtx } from "../../lib/commands";
import styles from "./mascot.module.css";

/** Floating mascot launcher + popover. v0 has no LLM: typing filters the command registry and Enter/click runs one. */
export function Mascot({ ctx }: { ctx: CmdCtx }) {
  const [open, setOpen] = useState(false);
  const [query, setQuery] = useState("");
  const btn = useRef<HTMLButtonElement>(null);
  const pop = useRef<HTMLDivElement>(null);
  const items = open ? filterCommands(COMMANDS, ctx, query) : [];

  const close = (refocus: boolean) => {
    setOpen(false);
    setQuery("");
    if (refocus) btn.current?.focus();
  };
  const run = (i: number) => {
    const cmd = items[i];
    if (!cmd) return;
    close(true);
    cmd.run(ctx);
  };
  const root = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!open) return;
    const onDown = (e: MouseEvent) => {
      if (!root.current?.contains(e.target as Node)) {
        setOpen(false);
        setQuery("");
        btn.current?.focus();
      }
    };
    document.addEventListener("click", onDown);
    return () => document.removeEventListener("click", onDown);
  }, [open]);
  useEffect(() => {
    if (open) pop.current?.querySelector("input")?.focus();
  }, [open]);

  const onKeyDown = (e: React.KeyboardEvent) => {
    if (e.key === "Escape") {
      e.preventDefault();
      e.stopPropagation();
      close(true);
    } else if (e.key === "Tab") {
      const f = [...(pop.current?.querySelectorAll<HTMLElement>("input, button") ?? [])];
      if (!f.length) return;
      const first = f[0], last = f[f.length - 1];
      const wrapTo = e.shiftKey ? (document.activeElement === first ? last : null) : document.activeElement === last ? first : null;
      if (wrapTo) {
        e.preventDefault();
        wrapTo.focus();
      }
    }
  };

  return (
    <div ref={root} className={styles.root}>
      {open && (
        <div ref={pop} role="dialog" aria-label="Mascot assistant" className={styles.popover} onKeyDown={onKeyDown}>
          <input
            aria-label="Ask for a command"
            placeholder="What do you want to do?"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === "Enter") {
                e.preventDefault();
                if (query.trim()) run(0); // empty query must not fire the first command
              }
            }}
          />
          <ul aria-label="Matching commands">
            {items.map((c, i) => (
              <li key={c.id}>
                <button type="button" onClick={() => run(i)}>
                  {c.group}: {c.title}
                </button>
              </li>
            ))}
          </ul>
          {items.length === 0 && <p role="status">No matching commands.</p>}
        </div>
      )}
      <button ref={btn} type="button" className={styles.launcher} aria-label="Mascot assistant" aria-expanded={open} aria-haspopup="dialog" onClick={() => (open ? close(true) : setOpen(true))}>
        <svg width="36" height="36" viewBox="0 0 36 36" aria-hidden="true" focusable="false">
          <circle cx="18" cy="18" r="16" fill="#6b8afd" />
          <circle cx="12.5" cy="15" r="2.5" fill="#fff" />
          <circle cx="23.5" cy="15" r="2.5" fill="#fff" />
          <path d="M11 23c2 3 12 3 14 0" stroke="#fff" strokeWidth="2" fill="none" strokeLinecap="round" />
        </svg>
      </button>
    </div>
  );
}
