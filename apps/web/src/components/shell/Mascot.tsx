"use client";

import { useEffect, useRef, useState } from "react";
import { filterCommands, type CmdCtx } from "../../lib/commands";
import { questions, type MascotContext } from "../../lib/mascot-context";
import { useExit } from "../../lib/use-exit";
import styles from "./mascot.module.css";

type About = Omit<MascotContext, "kind">;

/** The row that is active after an arrow key; -1 means none yet. */
export const stepActive = (active: number, count: number, down: boolean) => (count === 0 ? -1 : down ? (active + 1) % count : (active <= 0 ? count : active) - 1);

/** Floating mascot launcher + popover. No LLM: canned questions about the focused tab, and the command registry. */
export function Mascot({ ctx, ...about }: { ctx: CmdCtx } & About) {
  const [open, setOpen] = useState(false);
  const btn = useRef<HTMLButtonElement>(null);
  const root = useRef<HTMLDivElement>(null);
  const close = (refocus = true) => {
    setOpen(false);
    if (refocus) btn.current?.focus(); // not after a click elsewhere: that click chose its own focus
  };
  useEffect(() => {
    if (!open) return;
    const onDown = (e: MouseEvent) => {
      if (!root.current?.contains(e.target as Node)) close(false);
    };
    document.addEventListener("click", onDown);
    return () => document.removeEventListener("click", onDown);
  }, [open]);

  const exit = useExit(open, 160);
  const [opens, setOpens] = useState(0); // a reopen during the exit gets a fresh, focused popover

  return (
    <div ref={root} className={styles.root} data-3d={ctx.activeKind === "model" || undefined}>
      {exit.mounted && (
        // leaving: out of reach at once, then gone
        <div data-closing={exit.closing || undefined} inert={exit.closing} aria-hidden={exit.closing || undefined}>
          <MascotPopover key={opens} ctx={ctx} {...about} onClose={() => close()} />
        </div>
      )}
      <button ref={btn} type="button" data-variant="secondary" className={styles.launcher} aria-label="Mascot assistant" aria-expanded={open} aria-haspopup="dialog" onClick={() => { if (open) return close(); setOpens((n) => n + 1); setOpen(true); }}
        onPointerMove={(e) => look(e.currentTarget, e.clientX, e.clientY)} onPointerLeave={(e) => look(e.currentTarget)}>
        {/* the e-mark: a compass circle cut by the section line, with a pupil that looks */}
        <svg width="32" height="32" viewBox="0 0 32 32" aria-hidden="true" focusable="false">
          <path d="M5 16H27A11 11 0 1 0 24.4 23.1" fill="none" stroke="var(--ink)" strokeWidth="2" strokeLinecap="round" />
          <circle className={styles.pupil} cx="16" cy="16" r="3" fill="var(--accent)" />
        </svg>
      </button>
    </div>
  );
}

/** The pupil glances up to 1.5px toward the pointer; no argument looks ahead again. */
function look(el: HTMLElement, x?: number, y?: number) {
  const r = el.getBoundingClientRect();
  const dx = x === undefined ? 0 : x - (r.left + r.width / 2);
  const dy = y === undefined ? 0 : y - (r.top + r.height / 2);
  const k = 1.5 / Math.max(Math.hypot(dx, dy), 12);
  el.style.setProperty("--look", `${dx * k}px ${dy * k}px`);
}

/** Combobox + listbox, like the command palette. A question shows its answer here; a command runs and closes. */
export function MascotPopover({ ctx, issues, element, onClose }: { ctx: CmdCtx; onClose: () => void } & About) {
  const [query, setQuery] = useState("");
  const [picked, setPicked] = useState<string | null>(null); // by id: the list changes when the tab or selection does
  const [asked, setAsked] = useState<string | null>(null); // by id: the answer follows the current issues and selection
  const input = useRef<HTMLInputElement>(null);
  const answerBox = useRef<HTMLDivElement>(null);

  const words = query.toLowerCase().split(/\s+/).filter(Boolean);
  const asks = questions({ kind: ctx.activeKind, issues, element });
  const items = [
    ...asks.filter((q) => words.every((w) => q.label.toLowerCase().includes(w))).map((q) => ({ id: q.id, label: q.label, run: () => setAsked(q.id) })),
    ...filterCommands(ctx.commands, ctx, query).map((c) => ({
      id: c.id,
      label: `${c.group}: ${c.title}`,
      run: () => {
        onClose();
        c.run(ctx);
      },
    })),
  ];
  // without a query nothing is active until an arrow picks a row: Enter on the empty box must not run anything
  const active = Math.max(items.findIndex((i) => i.id === picked), words.length && items.length ? 0 : -1);
  const answer = asks.find((q) => q.id === asked);

  useEffect(() => input.current?.focus(), []);
  useEffect(() => {
    if (asked) answerBox.current?.scrollIntoView({ block: "nearest" });
  }, [asked]);

  const onKeyDown = (e: React.KeyboardEvent) => {
    if (e.key === "Escape") {
      e.preventDefault();
      e.stopPropagation();
      onClose();
    } else if (e.key === "Tab") {
      // the input and, once there is one, the answer (focusable so it can be scrolled by keyboard)
      e.preventDefault();
      if (document.activeElement === input.current && answer) answerBox.current?.focus();
      else input.current?.focus();
    }
  };
  const onInputKey = (e: React.KeyboardEvent) => {
    if (e.key === "ArrowDown" || e.key === "ArrowUp") {
      e.preventDefault();
      const next = items[stepActive(active, items.length, e.key === "ArrowDown")];
      if (!next) return;
      setPicked(next.id);
      document.getElementById(`mascot-${next.id}`)?.scrollIntoView({ block: "nearest" });
    } else if (e.key === "Enter") {
      e.preventDefault();
      items[active]?.run();
    }
  };

  return (
    <div role="dialog" aria-label="Mascot assistant" tabIndex={-1} className={styles.popover} onKeyDown={onKeyDown}>
      <input
        ref={input}
        role="combobox"
        aria-label="Ask for a command"
        aria-expanded="true"
        aria-controls="mascot-list"
        aria-activedescendant={items[active] ? `mascot-${items[active].id}` : undefined}
        aria-autocomplete="list"
        placeholder="What do you want to do?"
        value={query}
        onChange={(e) => {
          setQuery(e.target.value);
          setPicked(null);
          setAsked(null);
        }}
        onKeyDown={onInputKey}
      />
      <div ref={answerBox} role="region" aria-label="Answer" aria-live="polite" tabIndex={answer ? 0 : -1} /* NOSONAR S6845: the answer is focused to be read */ className={styles.answer}>
        {answer?.answer.map((line, i) => <p key={i}>{line}</p>)}
      </div>
      <ul role="listbox" id="mascot-list" aria-label="Questions and commands">
        {items.map((it, i) => (
          <li key={it.id} id={`mascot-${it.id}`} role="option" aria-selected={i === active} onMouseDown={(e) => e.preventDefault()} onClick={it.run}>
            {it.label}
          </li>
        ))}
      </ul>
      {items.length === 0 && <p role="status">No matching commands.</p>}
    </div>
  );
}
