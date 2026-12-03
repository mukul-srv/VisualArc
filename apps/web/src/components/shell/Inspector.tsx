import type { KeyboardEvent, Ref } from "react";
import { menuTarget } from "../../lib/menu-keys";
import styles from "./shell.module.css";

const TABS = ["Properties", "Provenance", "Versions", "Comments"] as const;
export type InspectorTab = (typeof TABS)[number];
export const inspectorTabOf = (v: unknown): InspectorTab => TABS.find((t) => t === v) ?? "Properties";

const EMPTY_TEXT: Record<Exclude<InspectorTab, "Properties">, string> = {
  Provenance: "The provenance view is not available yet.",
  Versions: "Version comparison is not available here yet.",
  Comments: "Comments are not available yet.",
};

/** The inspector's tabs. Tab bodies portal their panels into `rootRef` (Properties), which stays mounted and is only hidden,
 *  so the panels keep their state while another inspector tab is shown. */
export function Inspector({ tab, onTab, rootRef }: { tab: InspectorTab; onTab: (t: InspectorTab) => void; rootRef: Ref<HTMLDivElement> }) {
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
      <div ref={rootRef} className={styles.inspectorRoot} {...panel("Properties")} />
      {TABS.slice(1).map((t) => (
        <div key={t} {...panel(t)} tabIndex={0}>
          <p>{EMPTY_TEXT[t as keyof typeof EMPTY_TEXT]}</p>
        </div>
      ))}
    </>
  );
}
