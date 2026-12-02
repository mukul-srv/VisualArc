"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { logout } from "../../lib/auth";
import { MoreMenu } from "../MoreMenu";
import styles from "./shell.module.css";

// Navigation-only menus for now (commands arrive with the registry). Same <details> pattern as AppNav.
export function MenuBar({ onToggleSide, onTogglePanel, onToggleInspector }: { onToggleSide: () => void; onTogglePanel: () => void; onToggleInspector: () => void }) {
  const router = useRouter();
  return (
    <header className={styles.menu}>
      <nav aria-label="Menu" style={{ display: "flex", gap: 8 }}>
        <MoreMenu label="File">
          <Link href="/app/new">New project</Link>
          <Link href="/app/profile">Profile</Link>
          <button
            type="button"
            onClick={async () => {
              await logout();
              router.replace("/login");
            }}
          >
            Log out
          </button>
        </MoreMenu>
        <MoreMenu label="Edit">
          <span>No actions yet.</span>
        </MoreMenu>
        <MoreMenu label="View">
          <button type="button" onClick={onToggleSide}>Toggle sidebar</button>
          <button type="button" onClick={onTogglePanel}>Toggle panel</button>
          <button type="button" onClick={onToggleInspector}>Toggle inspector</button>
        </MoreMenu>
        <MoreMenu label="Project">
          <Link href="/app">All projects</Link>
        </MoreMenu>
        <MoreMenu label="Help">
          <span>No help topics yet.</span>
        </MoreMenu>
      </nav>
    </header>
  );
}
