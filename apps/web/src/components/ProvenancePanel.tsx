"use client";

import { useEffect, useState } from "react";
import type { Issue } from "../lib/api";
import { issuesFor, whyIssue, whySource, type CanonicalFloor } from "../lib/provenance-why";
import { PROVENANCE_LABEL, type Panel } from "../lib/selection";

export type Canonical = { floor: CanonicalFloor; issues: Issue[] };

/** One generation's canonical.json: undefined while loading, null when it cannot be read. */
export function useCanonical(url: string | null): Canonical | null | undefined {
  const [got, setGot] = useState<{ url: string; data: Canonical | null } | null>(null);
  useEffect(() => {
    if (!url) return;
    let live = true;
    fetch(url, { credentials: "include" })
      .then((r) => (r.ok ? r.json() : null))
      .then((c) => {
        const floor = c?.buildings?.[0]?.floors?.[0];
        return floor ? { floor, issues: c.issues ?? [] } : null;
      })
      .catch(() => null)
      .then((data) => live && setGot({ url, data }));
    return () => {
      live = false;
    };
  }, [url]);
  if (!url) return null;
  return got?.url === url ? got.data : undefined; // never another model's data
}

/** Where the selected element's values come from. `issues`: undefined while loading, null when unavailable. */
export function ProvenancePanel({ panel, issues, empty = "Select an element to see where its values come from.", note }: { panel: Panel | null; issues: Issue[] | null | undefined; empty?: string; note?: string }) {
  if (!panel) return <p>{empty}</p>;
  const tagged = panel.rows.filter((r) => r.provenance);
  const untagged = panel.rows.filter((r) => !r.provenance);
  const own = issues && issuesFor(panel.sources, issues);
  return (
    <section aria-label="Provenance of the selection">
      <h2 style={{ fontSize: 16 }}>
        {panel.title} {!panel.quietId && <code>{panel.id}</code>}
      </h2>
      {note && <p>{note}</p>}
      <p>
        <small>Explanations are written by Edifeye from the source tags and issue codes the engine recorded. They are not part of your drawing.</small>
      </p>
      <h3>Values</h3>
      {tagged.length === 0 && <p>No value of this element carries a source tag.</p>}
      <dl>
        {tagged.map((r) => (
          <div key={r.label} style={{ marginBottom: 6 }}>
            <dt>
              <i aria-hidden="true" className="prov mk" data-prov={r.provenance} /><b>{r.label}</b>: {r.value} [{PROVENANCE_LABEL[r.provenance!] ?? r.provenance}]
            </dt>
            <dd>{whySource(r.provenance!)}</dd>
          </div>
        ))}
      </dl>
      {untagged.length > 0 && <p>No source tag recorded for: {untagged.map((r) => r.label).join(", ")}.</p>}
      <h3>{panel.sourcesLabel}</h3>
      <ul style={{ paddingLeft: 18 }}>{panel.sources.length ? panel.sources.map((s) => <li key={s}>{s}</li>) : <li>No source entity recorded.</li>}</ul>
      <h3>Issues on these source entities</h3>
      {own === undefined ? (
        <p role="status">Loading issues…</p>
      ) : own === null ? (
        <p>Issues could not be loaded for this model.</p>
      ) : own.length === 0 ? (
        <p>No recorded issue names these entities. Other issues are in the Issues panel.</p>
      ) : (
        <ul style={{ paddingLeft: 18 }}>
          {own.map((i, n) => (
            <li key={n} style={{ overflowWrap: "anywhere" }}>
              <b>{whyIssue(i.code).title}</b>: {i.message} <br />
              {whyIssue(i.code).help}
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}
