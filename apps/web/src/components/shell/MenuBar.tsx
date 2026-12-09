"use client";

import { ThemeToggle } from "../ThemeToggle";
import { useEffect, useRef, useState } from "react";
import Link from "next/link";
import { hrefs } from "../../lib/tabs";
import { GROUPS, isEnabled, keyHint, type CmdCtx } from "../../lib/commands";
import { menuTarget } from "../../lib/menu-keys";
import { useExit } from "../../lib/use-exit";
import styles from "./shell.module.css";
import Wordmark from "../Wordmark";

type Menu = { label: string; items: { id: string; title: string; hint?: string; enabled: boolean; run?: () => void }[] };

/** WAI-ARIA menubar. Titles: Left/Right/Home/End move (an open menu follows), Down/Enter/Space open and focus the first
 *  item. Inside a menu: Up/Down/Home/End move, Left/Right switch menu, Esc closes and returns to the title, Tab closes.
 *  Every item is a registry command, so the menus, the palette and the shortcuts cannot drift apart. */
export function MenuBar({ ctx, project, userName }: { ctx: CmdCtx; project?: string; userName: string }) {
  const [open, setOpen] = useState<number | null>(null);
  const [last, setLast] = useState(0); // the menu that is animating out
  if (open !== null && open !== last) setLast(open);
  const exit = useExit(open !== null, 120);
  const shown = open ?? (exit.mounted ? last : null);
  const [stop, setStop] = useState(0); // the title that is in the tab order (roving)
  const bar = useRef<HTMLDivElement>(null);
  const menus: Menu[] = [
    ...GROUPS.map((g) => ({
      label: g,
      items: ctx.commands.filter((c) => c.group === g).map((c) => ({ id: c.id, title: c.title, hint: c.keybinding && keyHint(c.keybinding), enabled: isEnabled(c, ctx), run: () => c.run(ctx) })),
    })),
    { label: "Help", items: [{ id: "help.none", title: "No help topics yet.", enabled: false }] },
  ];
  const title = (i: number) => bar.current?.querySelector<HTMLElement>(`[data-title="${i}"]`);
  const items = (i: number) => [...(bar.current?.querySelectorAll<HTMLElement>(`[data-menu="${i}"] [role=menuitem]:not([aria-disabled=true])`) ?? [])];
  const focusTitle = (i: number) => {
    setStop(i);
    title(i)?.focus();
  };
  const openAt = (i: number, first: boolean) => {
    setOpen(i);
    setStop(i);
    if (first) requestAnimationFrame(() => (items(i)[0] ?? title(i))?.focus()); // a menu with nothing enabled keeps focus on its title
  };

  useEffect(() => {
    if (open === null) return;
    const out = (e: MouseEvent) => !bar.current?.contains(e.target as Node) && setOpen(null);
    document.addEventListener("click", out);
    return () => document.removeEventListener("click", out);
  }, [open]);

  const onTitleKey = (e: React.KeyboardEvent, i: number) => {
    const to = menuTarget(i, menus.length, e.key);
    if (to !== null) {
      e.preventDefault();
      focusTitle(to);
      if (open !== null) openAt(to, false);
    } else if (e.key === "ArrowDown" || e.key === "Enter" || e.key === " ") {
      e.preventDefault();
      openAt(i, true);
    } else if (e.key === "ArrowUp") {
      e.preventDefault();
      setOpen(i);
      requestAnimationFrame(() => items(i).at(-1)?.focus());
    } else if (e.key === "Escape") setOpen(null);
  };
  const onItemKey = (e: React.KeyboardEvent, i: number) => {
    const list = items(i);
    const at = list.indexOf(e.target as HTMLElement);
    const go = (n: number) => (e.preventDefault(), list[(n + list.length) % list.length]?.focus());
    if (e.key === "ArrowDown") go(at + 1);
    else if (e.key === "ArrowUp") go(at - 1);
    else if (e.key === "Home") go(0);
    else if (e.key === "End") go(list.length - 1);
    else if (e.key === "ArrowRight" || e.key === "ArrowLeft") {
      e.preventDefault();
      const to = menuTarget(i, menus.length, e.key) ?? i;
      focusTitle(to);
      openAt(to, true);
    } else if (e.key === "Escape") {
      e.preventDefault();
      setOpen(null);
      focusTitle(i);
    } else if (e.key === "Tab") setOpen(null);
  };

  return (
    <header className={styles.menu}>
      <span aria-hidden="true" className={styles.brand}>
        <Wordmark size="menu" />
        <svg className={styles.brandMark}><use href="#edifeye-mark" /></svg>
      </span>
      <div ref={bar} role="menubar" aria-label="Menu" className={styles.menubar}>
        {menus.map((m, i) => (
          <div key={m.label} className={styles.menuGroup}>
            <button
              type="button"
              role="menuitem"
              data-title={i}
              aria-haspopup="menu"
              aria-expanded={open === i}
              tabIndex={stop === i ? 0 : -1}
              onClick={() => (open === i ? setOpen(null) : openAt(i, false))}
              onFocus={() => setStop(i)}
              onKeyDown={(e) => onTitleKey(e, i)}
            >
              {m.label}
            </button>
            {shown === i && (
              <div role="menu" aria-label={m.label} data-menu={i} className={styles.menuList}
                data-closing={exit.closing || undefined} inert={exit.closing} aria-hidden={exit.closing || undefined}>
                {m.items.map((it) => (
                  <button
                    key={it.id}
                    type="button"
                    role="menuitem"
                    tabIndex={-1}
                    aria-disabled={!it.enabled || undefined}
                    onKeyDown={(e) => onItemKey(e, i)}
                    onClick={() => {
                      if (!it.enabled || !it.run) return;
                      setOpen(null);
                      focusTitle(i);
                      it.run();
                    }}
                  >
                    {it.title}
                    {it.hint && <small> {it.hint}</small>}
                  </button>
                ))}
              </div>
            )}
          </div>
        ))}
      </div>
      <span className={styles.project}>{project}</span>
      <ThemeToggle className={styles.theme} />
      <Link href={hrefs.profile} className={styles.face} aria-label="Your profile" title={userName}>
        <span aria-hidden="true">{userName.trim().charAt(0).toUpperCase()}</span>
      </Link>
    </header>
  );
}
