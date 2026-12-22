"use client";

import { useEffect, useState } from "react";
import { diffVersions, getVersion, listVersions, shortDate, type VersionChange, type VersionInfo } from "../lib/projects";
import { onProjectsChanged } from "../lib/shell-events";
import { floorNames, groupChanges, showValue } from "../lib/version-diff";
import { Hint } from "./Hint";

type Diff = { key: string; changes: VersionChange[]; names: Record<string, string> } | { key: string; error: string };

/** Compare two saved versions of one project (what each version records, not the geometry inside a generation). */
export function VersionDiffPanel({ projectId }: { projectId: string }) {
  const [tick, setTick] = useState(0); // re-read on Refresh and when this window changes a project
  const [list, setList] = useState<VersionInfo[] | { error: string } | null>(null);
  const [from, setFrom] = useState<number | null>(null); // null: follow the one before the latest
  const [to, setTo] = useState<number | null>(null); // null: follow the latest
  const [diff, setDiff] = useState<Diff | null>(null);
  useEffect(() => onProjectsChanged(() => setTick((t) => t + 1)), []);
  useEffect(() => {
    let live = true;
    void listVersions(projectId).then((r) => live && setList(r.ok ? r.items : { error: r.message }));
    return () => {
      live = false;
    };
  }, [projectId, tick]);

  const versions = Array.isArray(list) ? list : []; // newest first
  const a = from ?? versions[1]?.number;
  const b = to ?? versions[0]?.number;
  const key = versions.length > 1 ? `${a}:${b}` : null;
  useEffect(() => {
    if (!key) return;
    let live = true;
    const [x, y] = key.split(":").map(Number);
    void Promise.all([diffVersions(projectId, x, y), getVersion(projectId, x), getVersion(projectId, y)]).then(([d, va, vb]) => {
      if (!live) return;
      if (d.ok && va.ok && vb.ok) setDiff({ key, changes: d.changes, names: floorNames(va.snapshot, vb.snapshot) });
      else setDiff({ key, error: [d, va, vb].flatMap((r) => (r.ok ? [] : [r.message]))[0] });
    });
    return () => {
      live = false;
    };
  }, [projectId, key]);

  const refresh = (
    <button type="button" onClick={() => setTick((t) => t + 1)}>
      Refresh versions
    </button>
  );
  if (list === null) return <p role="status">Loading versions…</p>;
  if (!Array.isArray(list))
    return (
      <>
        <p role="alert">Versions could not be loaded: {list.error}</p>
        {refresh}
      </>
    );
  if (!key)
    return (
      <>
        <p>This project has fewer than two versions, so there is nothing to compare yet.</p>
        {refresh}
      </>
    );
  const picker = (label: string, value: number, set: (n: number) => void) => (
    <label style={{ display: "block", marginBottom: 4 }}>
      {label}{" "}
      <select value={value} onChange={(e) => set(Number(e.target.value))} style={{ maxWidth: "100%" }}>
        {versions.map((v) => (
          <option key={v.number} value={v.number}>
            {v.number}: {v.message} ({shortDate(v.created_at)})
          </option>
        ))}
      </select>
    </label>
  );
  const shown = diff?.key === key ? diff : null; // never another pair's result
  return (
    <section aria-label="Version comparison" style={{ overflowWrap: "anywhere" }}>
      <ol aria-label="Revisions" className="revisions">
        {versions.map((v) => (
          <li key={v.number} data-on={v.number === a || v.number === b || undefined}>
            <b>v{v.number}</b>
            <span>{shortDate(v.created_at)}</span>
            {(v.number === a || v.number === b) && <em>{v.number === a && v.number === b ? "From and To" : v.number === a ? "From" : "To"}</em>}
            <p>{v.message}</p>
          </li>
        ))}
      </ol>
      {picker("From version", a!, setFrom)}
      {picker("To version", b!, setTo)}
      {refresh}
      <p><Hint text="Compares what each version records: floors, edits, generation ids, parameters, materials and lighting. Geometry inside a generation is not compared: a changed generation id says the floor points to another generated model, not what moved in it." /></p>
      {!shown ? (
        <p role="status">Comparing…</p>
      ) : "error" in shown ? (
        <p role="alert">Comparison could not be loaded: {shown.error}</p>
      ) : shown.changes.length === 0 ? (
        <p role="status">No recorded differences between these versions.</p>
      ) : (
        <>
          <p role="status">
            {shown.changes.length} recorded {shown.changes.length === 1 ? "difference" : "differences"}.
          </p>
          {groupChanges(shown.changes, shown.names).map((g) => (
            <div key={g.title}>
              <h3>{g.title}</h3>
              <ul aria-label={g.title} className="diff">
                {g.items.map((c) => (
                  <li key={JSON.stringify(c.path)} data-kind={c.kind}>
                    <span aria-hidden="true" className="diff-glyph">{c.kind === "added" ? "+" : c.kind === "removed" ? "−" : "~"}</span>
                    <b>{c.label}</b>: {c.kind}
                    {"before" in c && <div>Before: {showValue(c.before)}</div>}
                    {"after" in c && <div>After: {showValue(c.after)}</div>}
                  </li>
                ))}
              </ul>
            </div>
          ))}
        </>
      )}
    </section>
  );
}
