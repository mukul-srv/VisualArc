"use client";

import { useEffect, useRef, useState } from "react";
import { Hint } from "./Hint";
import { useRouter } from "next/navigation";
import { deleteGeneration, deleteProject, listProjects, recentGenerations, renameGeneration, saveAsProject, shortDate, type ProjectSummary, type RecentGeneration } from "../lib/projects";
import { emitProjectsChanged, onProjectsChanged } from "../lib/shell-events";
import { hrefs } from "../lib/tabs";
import { ProjectList, RecentList } from "./lists";
import styles from "./dashboard.module.css";

/** `onSaved`: the shell swaps the unsaved model's tab for the new project's. */
export function Dashboard({ onSaved }: { onSaved?: (generationId: string, projectId: string) => void } = {}) {
  const [projects, setProjects] = useState<ProjectSummary[] | null>(null);
  const [recent, setRecent] = useState<RecentGeneration[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [listFailed, setListFailed] = useState(false);
  const [recentFailed, setRecentFailed] = useState(false);
  const [busy, setBusy] = useState(false);
  const [deleted, setDeleted] = useState(false); // arrived from deleting a project

  const router = useRouter();
  const unsaved = recent.filter((g) => !g.project_id); // models already in a project are found under My projects
  const seq = useRef(0); // a stale response (an older reload) must not overwrite a newer one
  const reload = () => {
    const mine = ++seq.current;
    setListFailed(false);
    setRecentFailed(false);
    void listProjects().then((r) => mine === seq.current && (r.ok ? setProjects(r.items) : (setListFailed(true), setProjects(null))));
    void recentGenerations().then((r) => mine === seq.current && (r.ok ? setRecent(r.items) : setRecentFailed(true)));
  };
  useEffect(() => {
    queueMicrotask(reload);
    const off = onProjectsChanged(reload);
    queueMicrotask(() => setDeleted(new URLSearchParams(window.location.search).has("deleted")));
    return off;
  }, []);
  async function act(call: () => Promise<{ ok: boolean; message?: string }>, then: () => void) {
    setBusy(true);
    setError(null);
    const r = await call();
    setBusy(false);
    if (r.ok) {
      emitProjectsChanged(); // the Explorer lists the same projects
      then();
    }
    else setError(r.message ?? "Something went wrong. Try again.");
  }
  return (
    <main className={styles.page}>
      <header className={styles.titleBlock}>
        <h1>My projects</h1>
        {projects && projects.length > 0 && (
          <dl>
            <div><dt>Projects</dt><dd>{projects.length}</dd></div>
            <div><dt>Floors</dt><dd>{projects.reduce((n, p) => n + p.floor_count, 0)}</dd></div>
            <div><dt>Last change</dt><dd>{shortDate(projects.map((p) => p.updated_at).sort().at(-1)!)}</dd></div>
          </dl>
        )}
      </header>
      {deleted && <p role="status">Project deleted.</p>}
      {error && <p role="alert" className={styles.error}>{error}</p>}
      {projects === null && !listFailed && <p role="status">Loading…</p>}
      {listFailed && (
        <div role="alert" className={styles.error}>
          <p>Could not load your projects.</p>
          <button type="button" onClick={reload}>Try again</button>
        </div>
      )}
      {projects && <ProjectList projects={projects} busy={busy} onAdded={(pid, f) => { emitProjectsChanged(); router.push(f ? hrefs.model(pid, f) : hrefs.project(pid)); }} onDelete={(p) => act(() => deleteProject(p.id), reload)} />}
      {unsaved.length > 0 && (
        <section id="unsaved" aria-labelledby="unsaved-h">
          <h2 id="unsaved-h">Unsaved models</h2>
          <Hint text="Save one to keep it and share it." />
        </section>
      )}
      {recentFailed && (
        <div role="alert" className={styles.error}>
          <p>Could not load your unsaved models.</p>
          <button type="button" onClick={reload}>Try again</button>
        </div>
      )}
      {unsaved.length > 0 && <RecentList items={unsaved} busy={busy}
        onRename={(gid, name) => act(() => renameGeneration(gid, name), reload)}
        onDelete={(gid) => act(() => deleteGeneration(gid), reload)}
        onSave={async (gid, name) => {
          setBusy(true);
          setError(null);
          const r = await saveAsProject(gid, name);
          setBusy(false);
          if (!r.ok) {
            setError(r.message);
            return false;
          }
          emitProjectsChanged();
          const pid = String(r.project_id);
          if (onSaved) onSaved(gid, pid);
          else router.push(hrefs.project(pid)); // straight into the shell tab, no redirect hop
          return true;
        }} />}
    </main>
  );
}
