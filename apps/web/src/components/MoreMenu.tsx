import type { ReactNode } from "react";
import styles from "./dashboard.module.css";

/** Rarely used actions behind one control, collapsed by default (a native <details>, so it works with
 *  the keyboard and without script). Nothing is removed: every action is one click further away. */
export function MoreMenu({ label = "More", title, children }: { label?: ReactNode; title?: string; children: ReactNode }) {
  return (
    <details
      className={styles.more}
      onKeyDown={(e) => {
        // Esc closes the menu and returns to its button; a dialog opened from inside handles its own Esc
        if (e.key !== "Escape" || !e.currentTarget.open || (e.target as Element).closest("dialog")) return;
        e.currentTarget.open = false;
        e.currentTarget.querySelector("summary")?.focus();
      }}
    >
      <summary title={title}>{label}</summary>
      <span className={styles.moreBody}>{children}</span>
    </details>
  );
}
