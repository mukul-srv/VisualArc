"use client";

import { COMMANDS, GROUPS, isEnabled, keyHint, type CmdCtx } from "../../lib/commands";
import { MoreMenu } from "../MoreMenu";
import styles from "./shell.module.css";

// Every item is a registry command, so the menus, the palette and the shortcuts cannot drift apart.
export function MenuBar({ ctx }: { ctx: CmdCtx }) {
  return (
    <header className={styles.menu}>
      <nav aria-label="Menu" style={{ display: "flex", gap: 8 }}>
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
