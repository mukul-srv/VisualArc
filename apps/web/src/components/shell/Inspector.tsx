import { useState, type KeyboardEvent, type Ref } from "react";
import type { Anchor, Choice } from "../../lib/comments";
import { menuTarget } from "../../lib/menu-keys";
import { CommentsPanel, type Drafts } from "../CommentsPanel";
import { VersionDiffPanel } from "../VersionDiffPanel";
import styles from "./shell.module.css";

const TABS = ["Properties", "Provenance", "Versions", "Comments"] as const;
export type InspectorTab = (typeof TABS)[number];
export const inspectorTabOf = (v: unknown): InspectorTab => TABS.find((t) => t === v) ?? "Properties";

/** The inspector's tabs. Tab bodies portal into `rootRef` (Properties) and `provenanceRef`; both stay mounted and are only
 *  hidden, so the panels keep their state while another inspector tab is shown. An empty slot shows its fallback text.
 *  Versions and Comments are the shell's own (they follow `projectId`) and are only mounted, and so only fetch, while shown. */
export function Inspector({ tab, onTab, rootRef, provenanceRef, projectId = null, anchor = null }: { anchor?: Anchor | null; projectId?: string | null; tab: InspectorTab; onTab: (t: InspectorTab) => void; rootRef: Ref<HTMLDivElement>; provenanceRef: Ref<HTMLDivElement> }) {
  const [drafts, setDrafts] = useState<Drafts>({}); // unsent comments outlive the Comments panel
  const [choices, setChoices] = useState<Record<string, Choice | undefined>>({}); // so does the target kind, per project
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
      <div role="tablist" tabIndex={-1} aria-label="Inspector sections" data-segmented className={styles.inspectorTabs} onKeyDown={onKeyDown}>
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
      <div {...panel("Provenance")} tabIndex={0} /* NOSONAR S6845: a scrollable panel must be keyboard focusable */>
        <div ref={provenanceRef} className={styles.slot} />
        <p>No element can be selected in this view.</p>
      </div>
      <div {...panel("Versions")} tabIndex={0} /* NOSONAR S6845: a scrollable panel must be keyboard focusable */>
        {tab === "Versions" && (projectId ? <VersionDiffPanel key={projectId} projectId={projectId} /> : <p>No project in this view.</p>)}
      </div>
      <div {...panel("Comments")} tabIndex={0} /* NOSONAR S6845: a scrollable panel must be keyboard focusable */>
        {tab === "Comments" && (projectId ? <CommentsPanel key={projectId} projectId={projectId} anchor={anchor} choice={choices[projectId]} setChoice={(f) => setChoices((all) => ({ ...all, [projectId]: f(all[projectId]) }))} drafts={drafts} setDrafts={setDrafts} /> : <p>No project in this view.</p>)}
      </div>
    </>
  );
}
