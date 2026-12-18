"use client";

import type { Issue } from "../../lib/api";
import { clearFinishedJobs, useJobs, type JobEntry } from "../../lib/job-store";
import { STAGE_LABEL } from "../../lib/jobs";
import { problemCount } from "../../lib/issues";
import { menuTarget } from "../../lib/menu-keys";
import { IssueList } from "../IssueList";

/** Status text for the job in flight (the newest running one), or null. */
export const jobStatus = (jobs: readonly JobEntry[]): string | null => {
  const j = jobs.find((x) => x.state === "running");
  return j ? `${j.label}: ${STAGE_LABEL[j.stage] ?? j.stage} (${j.progress}%)` : null;
};

const TABS = ["Issues", "Jobs"] as const;
export type PanelTab = (typeof TABS)[number];

export function BottomPanel({ issues, tab, onTab: setTab }: { issues: Issue[]; tab: PanelTab; onTab: (t: PanelTab) => void }) {
  const jobs = useJobs();
  const onKeyDown = (e: React.KeyboardEvent) => {
    const i = menuTarget(TABS.indexOf(tab), TABS.length, e.key);
    if (i === null || e.altKey) return;
    e.preventDefault();
    setTab(TABS[i]);
    document.getElementById(`bottom-tab-${TABS[i]}`)?.focus();
  };
  return (
    <>
      <div role="tablist" aria-label="Panel sections" data-segmented onKeyDown={onKeyDown}>
        {TABS.map((t) => (
          <button key={t} type="button" role="tab" id={`bottom-tab-${t}`} aria-selected={tab === t} aria-controls="bottom-panel-body" tabIndex={tab === t ? 0 : -1} onClick={() => setTab(t)}>
            {t}
            {t === "Issues" && problemCount(issues) > 0 ? ` (${problemCount(issues)})` : ""}
          </button>
        ))}
      </div>
      <div role="tabpanel" id="bottom-panel-body" aria-labelledby={`bottom-tab-${tab}`}>
        {tab === "Issues" ? (
          issues.length === 0 ? <p>No issues for the active tab.</p> : <IssueList issues={issues} />
        ) : jobs.length === 0 ? (
          <p>No jobs yet.</p>
        ) : (
          <>
            <ul aria-label="Jobs">
              {jobs.map((j) => (
                <li key={j.id}>
                  {j.label}:{" "}
                  {j.state === "running" ? `${STAGE_LABEL[j.stage] ?? j.stage} (${j.progress}%)` : j.state === "succeeded" ? "Done" : `Failed${j.error ? `: ${j.error}` : ""}`}
                </li>
              ))}
            </ul>
            <button type="button" onClick={clearFinishedJobs} disabled={jobs.every((j) => j.state === "running")}>Clear finished</button>
          </>
        )}
      </div>
    </>
  );
}
