"use client";

import { Suspense } from "react";
import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { Dashboard } from "../Dashboard";
import { ProfileForm } from "../ProfileForm";
import { ProjectView } from "../ProjectView";
import { UploadFlow } from "../UploadFlow";
import { viewerUrl } from "../../lib/project";
import { uploadKey } from "../../lib/upload-state";
import type { Tab, TabState } from "../../lib/tabs";
import styles from "./shell.module.css";

const tabId = (key: string) => `tab-${key}`;
const panelId = (key: string) => `panel-${key}`;

// UploadFlow reads the live URL, so it only mounts while its tab is the active one.
function Keyed() {
  return <UploadFlow key={uploadKey(useSearchParams().toString())} />;
}

function Body({ tab, active, welcomeKey }: { tab: Tab; active: boolean; welcomeKey: string }) {
  const u = new URL(tab.href, "http://shell.local");
  const id = decodeURIComponent(u.pathname.split("/")[3] ?? "");
  switch (tab.kind) {
    case "welcome":
      return <Dashboard key={welcomeKey} />;
    case "profile":
      return <ProfileForm />;
    case "project":
      return <ProjectView key={id} id={id} />;
    case "new":
      return active ? (
        <Suspense fallback={null}>
          <Keyed />
        </Suspense>
      ) : null;
    case "plan":
      return (
        <main>
          <h1>Plan editor</h1>
          <p>The plan editor opens in a tab in a later step. For now, edit plans from the <Link href={`/app/projects/${encodeURIComponent(id)}`}>project page</Link>.</p>
        </main>
      );
    case "model": {
      const v = u.searchParams.get("version");
      return (
        <main>
          <h1>Model</h1>
          <p>The 3D model opens in a tab in a later step. <Link href={viewerUrl(id, u.searchParams.get("floor") ?? undefined, v ? Number(v) : undefined)}>Open the model viewer</Link>.</p>
        </main>
      );
    }
  }
}

// Keep-alive: every open tab stays mounted; only the active panel is shown, so edits and scenes survive tab switches.
export function EditorArea({ state, welcomeKey, onSelect, onClose }: { state: TabState; welcomeKey: string; onSelect: (key: string) => void; onClose: (key: string) => void }) {
  return (
    <div className={styles.editor}>
      <div className={styles.strip}>
        <div role="tablist" aria-label="Open tabs" className={styles.tabs}>
          {state.tabs.map((t) => (
            <button key={t.key} type="button" role="tab" id={tabId(t.key)} aria-selected={t.key === state.active} aria-controls={panelId(t.key)} onClick={() => onSelect(t.key)}>
              {t.title}
            </button>
          ))}
        </div>
        {/* a tablist may only hold tabs, so the close buttons sit beside it */}
        <div role="group" aria-label="Close tabs" className={styles.tabs}>
          {state.tabs.map((t) => (
            <button key={t.key} type="button" aria-label={`Close ${t.title}`} onClick={() => onClose(t.key)}>
              &times;
            </button>
          ))}
        </div>
      </div>
      {state.tabs.map((t) => (
        <div key={t.key} role="tabpanel" id={panelId(t.key)} aria-labelledby={tabId(t.key)} hidden={t.key !== state.active} className={styles.panel}>
          <Body tab={t} active={t.key === state.active} welcomeKey={welcomeKey} />
        </div>
      ))}
    </div>
  );
}
