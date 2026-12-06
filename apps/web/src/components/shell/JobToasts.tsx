"use client";

import { useEffect } from "react";
import { dismissToast, toastsOf, useJobs, type JobEntry } from "../../lib/job-store";
import styles from "./shell.module.css";
import Icon from "../Icon";

const SUCCESS_MS = 6000;

function Toast({ job, onShow }: { job: JobEntry; onShow: () => void }) {
  const failed = job.state === "failed";
  useEffect(() => {
    if (failed) return; // errors stay until the user acts
    const t = setTimeout(() => dismissToast(job.id), SUCCESS_MS);
    return () => clearTimeout(t);
  }, [job.id, failed]);
  return (
    <div className={`${styles.toast} glass`} data-state={job.state}>
      <Icon name={failed ? "alert" : "check"} className={failed ? undefined : "draw-check"} />
      <span>
        {job.label}: {failed ? `Failed${job.error ? `: ${job.error}` : ""}` : "Done"}
      </span>
      {failed && (
        <>
          <button type="button" onClick={() => { dismissToast(job.id); onShow(); }}>Show in Jobs</button>
          <button type="button" aria-label={`Dismiss ${job.label} notification`} data-variant="icon" onClick={() => dismissToast(job.id)}>
            <Icon name="close" />
          </button>
        </>
      )}
    </div>
  );
}

/** Finished jobs, announced politely. It has its own row of the shell grid, so it never covers a control. The live
 *  region stays mounted while empty, otherwise screen readers miss the first message. */
export function JobToasts({ onShow }: { onShow: () => void }) {
  const jobs = useJobs();
  return (
    <div role="status" aria-label="Job notifications" aria-atomic="false" className={styles.toasts}>
      {toastsOf(jobs).map((j) => (
        <Toast key={j.id} job={j} onShow={onShow} />
      ))}
    </div>
  );
}
