import type { KeyboardEvent, Ref } from "react";
import { menuTarget } from "../../lib/menu-keys";
import { VersionDiffPanel } from "../VersionDiffPanel";
import styles from "./shell.module.css";

const TABS = ["Properties", "Provenance", "Versions", "Comments"] as const;
export type InspectorTab = (typeof TABS)[number];
export const inspectorTabOf = (v: unknown): InspectorTab => TABS.find((t) => t === v) ?? "Properties";

/** The inspector's tabs. Tab bodies portal into `rootRef` (Properties) and `provenanceRef`; both stay mounted and are only
 *  hidden, so the panels keep their state while another inspector tab is shown. An empty slot shows its fallback text.
 *  Versions is the shell's own (it follows `projectId`) and is only mounted, and so only fetches, while shown. */
export function Inspector({ tab, onTab, rootRef, provenanceRef, projectId = null }: { projectId?: string | null; tab: InspectorTab; onTab: (t: InspectorTab) => void; rootRef: Ref<HTMLDivElement>; provenanceRef: Ref<HTMLDivElement> }) {
  const onKeyDown = (e: KeyboardEvent) => {
    const i = menuTarget(TABS.indexOf(tab), TABS.length, e.key);
    if (i === null || e.altKey) return;
    e.preventDefault();
    onTab(TABS[i]);
    document.getElementById(`inspector-tab-${TABS[i]}`)?.focus();
  };
  const panel = (t: InspectorTab) => ({ role: "tabpanel", id: `inspector-panel-${t}`, "aria-labelledby": `inspector-tab-${t}`, hidden: tab !== t });
  return (
    <>
      <div role="tablist" aria-label="Inspector sections" className={styles.inspectorTabs} onKeyDown={onKeyDown}>
        {TABS.map((t) => (
          <button key={t} type="button" role="tab" id={`inspector-tab-${t}`} aria-selected={tab === t} aria-controls={`inspector-panel-${t}`} tabIndex={tab === t ? 0 : -1} onClick={() => onTab(t)}>
            {t}
          </button>
        ))}
      </div>
      <div {...panel("Properties")}>
        <div ref={rootRef} className={styles.slot} />
        <p>No properties for this view.</p>
      </div>
      <div {...panel("Provenance")} tabIndex={0}>
        <div ref={provenanceRef} className={styles.slot} />
        <p>No element can be selected in this view.</p>
      </div>
      <div {...panel("Versions")} tabIndex={0}>
        {tab === "Versions" && (projectId ? <VersionDiffPanel key={projectId} projectId={projectId} /> : <p>No project in this view.</p>)}
      </div>
      <div {...panel("Comments")} tabIndex={0}>
        <p>Comments are not available yet.</p>
      </div>
    </>
  );
}
