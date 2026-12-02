"use client";

import { COMMANDS, GROUPS, isEnabled, keyHint, type CmdCtx } from "../../lib/commands";
import { menuTarget } from "../../lib/menu-keys";
import { MoreMenu } from "../MoreMenu";
import styles from "./shell.module.css";

// Every item is a registry command, so the menus, the palette and the shortcuts cannot drift apart.
// Keys on the menu titles: Left/Right/Home/End move between menus (an open menu stays open), Down opens the menu and
// focuses its first enabled item; Up/Down move inside an open menu, Esc closes it and returns to its title.
function onMenuKeys(e: React.KeyboardEvent<HTMLElement>) {
  const t = e.target as HTMLElement;
  const titles = [...e.currentTarget.querySelectorAll<HTMLElement>("details > summary")];
  const menu = t.closest("details");
  if (t.tagName === "SUMMARY") {
    const to = menuTarget(titles.indexOf(t), titles.length, e.key);
    if (to !== null) {
      e.preventDefault();
      const wasOpen = menu?.open;
      if (wasOpen && menu) menu.open = false;
      titles[to].focus();
      if (wasOpen) (titles[to].parentElement as HTMLDetailsElement).open = true;
    } else if (e.key === "ArrowDown" && menu) {
      e.preventDefault();
      menu.open = true;
      menu.querySelector<HTMLElement>("button:not(:disabled)")?.focus();
    }
  } else if (menu && (e.key === "ArrowDown" || e.key === "ArrowUp")) {
    e.preventDefault();
    const items = [...menu.querySelectorAll<HTMLElement>("button:not(:disabled)")];
    const i = items.indexOf(t);
    items[(i + (e.key === "ArrowDown" ? 1 : items.length - 1)) % items.length]?.focus();
  } else if (menu && e.key === "Escape") {
    e.preventDefault();
    menu.open = false;
    menu.querySelector("summary")?.focus();
  }
}

export function MenuBar({ ctx }: { ctx: CmdCtx }) {
  return (
    <header className={styles.menu}>
      <nav aria-label="Menu" style={{ display: "flex", gap: 8 }} onKeyDown={onMenuKeys}>
        {GROUPS.map((g) => (
          <MoreMenu key={g} label={g}>
            {COMMANDS.filter((c) => c.group === g).map((c) => (
              <button key={c.id} type="button" disabled={!isEnabled(c, ctx)} onClick={() => c.run(ctx)}>
                {c.title}
                {c.keybinding && <small> {keyHint(c.keybinding)}</small>}
              </button>
            ))}
          </MoreMenu>
        ))}
        <MoreMenu label="Help">
          <span>No help topics yet.</span>
        </MoreMenu>
      </nav>
    </header>
  );
}
