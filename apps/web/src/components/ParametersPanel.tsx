"use client";

import Icon from "./Icon";
import Link from "next/link";
import { useCallback, useEffect, useRef, useState } from "react";
import { changeParametersJob, STAGE_LABEL } from "../lib/jobs";
import { diffParameters, HOUSE_STYLES, legacyNotice, PARAM_LABEL, ROOF_STYLES } from "../lib/parameters";
import { HELP, PARAM_HELP } from "../lib/help";
import { Hint } from "./Hint";
import { getParameters, type ProjectParam } from "../lib/projects";
import type { Issue } from "../lib/api";
import { IssueList } from "./IssueList";
import styles from "./dashboard.module.css";

const ESSENTIAL = ["wall_height", "ceiling_height", "house_style", "roof_type", "roof_pitch"]; // what most people change
const OTHER = (loaded: Record<string, ProjectParam>) => Object.keys(loaded).filter((k) => !ESSENTIAL.includes(k));

export function RoofPicker({ label, value, disabled, onPick }: { label: string; value: string; disabled: boolean; onPick: (v: string) => void }) {
  return (
    <div role="radiogroup" aria-label={label} className={styles.roofRow}>
      {ROOF_STYLES.map((t) => (
        <label key={t.value} title={t.name}>
          <input type="radio" name="roof_type" value={t.value} aria-label={t.name} checked={value === t.value} disabled={disabled} onChange={() => onPick(t.value)} />
          <span><Icon name={t.icon} /></span>
        </label>
      ))}
      {!ROOF_STYLES.some((t) => t.value === value) && ( // a value the control has no glyph for (for example terrace): shown, not hidden
        <label title={value}>
          <input type="radio" name="roof_type" value={value} aria-label={value} checked readOnly />
          <span style={{ fontSize: 11, padding: "0 6px", width: "auto" }}>{value}</span>
        </label>
      )}
    </div>
  );
}

function ParamTable({ names, loaded, text, setText, onPick, disabled }: {
  names: string[];
  loaded: Record<string, ProjectParam>;
  text: Record<string, string>;
  setText: (t: Record<string, string>) => void;
  onPick: (k: string) => void;
  disabled: boolean;
}) {
  return (
    <table className={styles.table}>
      <tbody>
        {names.filter((k) => loaded[k]).map((k) => (
          <tr key={k}>
            <th scope="row" style={{ textAlign: "left", fontWeight: 400 }}>
              <label htmlFor={`param-${k}`}>{PARAM_LABEL[k] ?? k}</label>
              <Hint text={PARAM_HELP[k] ?? ""} />
            </th>
            <td>
              {k === "house_style" ? (
                <select id={`param-${k}`} value={text[k] ?? ""} disabled={disabled} onChange={(e) => { setText({ ...text, [k]: e.target.value }); onPick(k); }}>
                  {HOUSE_STYLES.map((s) => <option key={s.value} value={s.value}>{s.name}</option>)}
                </select>
              ) : k === "roof_type" ? (
                <RoofPicker label={PARAM_LABEL[k]} value={text[k]} disabled={disabled} onPick={(v) => { setText({ ...text, [k]: v }); onPick(k); }} />
              ) : (
                <input id={`param-${k}`} inputMode="decimal" value={text[k] ?? ""} disabled={disabled} onChange={(e) => setText({ ...text, [k]: e.target.value })} />
              )}
            </td>
            <td title={HELP.provenance}>{loaded[k].source === "user_provided" ? "set by you" : loaded[k].source === "inferred" ? "from room names" : "default"}</td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

// Project parameters with provenance. Saving regenerates every floor (a job) as one new version;
// emptying a user-specified field returns it to the preset default.
export function ParametersPanel({ projectId, readOnly, onChanged }: { projectId: string; readOnly: boolean; onChanged: () => void }) {
  const [loaded, setLoaded] = useState<Record<string, ProjectParam> | null>(null);
  const [text, setText] = useState<Record<string, string>>({});
  const [picked, setPicked] = useState<string[]>([]); // explicit choices (roof style control)
  const [status, setStatus] = useState<string | null>(null);
  const [errors, setErrors] = useState<string[]>([]);
  const [busy, setBusy] = useState(false);
  const [issues, setIssues] = useState<Issue[]>([]); // what the last regeneration reported
  const [saved, setSaved] = useState<number | null>(null); // version it produced
  const [legacy, setLegacy] = useState<string[]>([]); // floors that predate stored settings: cannot be rebuilt

  const abort = useRef<AbortController | null>(null); // detaches this view's progress callback when it goes away; the job keeps running and finishes in the job store
  useEffect(() => {
    const c = new AbortController();
    abort.current = c;
    return () => c.abort();
  }, []);
  const loadSeq = useRef(0);
  const load = useCallback(async () => {
    const mine = ++loadSeq.current;
    const r = await getParameters(projectId);
    if (mine !== loadSeq.current) return; // a newer load (another project) owns the state
    if (!r.ok) return setErrors([r.message]);
    const params: Record<string, ProjectParam> = {};
    for (const [k, v] of Object.entries(r)) if (k !== "ok" && !k.startsWith("_")) params[k] = v as ProjectParam;
    setLegacy(((r as Record<string, unknown>)._legacy_floors as string[] | undefined) ?? []);
    setLoaded(params);
    setPicked([]);
    setText(Object.fromEntries(Object.entries(params).map(([k, p]) => [k, k === "house_style" && p.source !== "user_provided" ? "" : String(p.value)]))); // unset style reads "Automatic"
  }, [projectId]);
  useEffect(() => {
    queueMicrotask(load);
  }, [load]);

  async function save() {
    if (!loaded) return;
    const d = diffParameters(loaded, text, picked);
    if (!d.ok) return setErrors(d.errors);
    if (!Object.keys(d.values).length) return setErrors(["Nothing changed."]);
    setErrors([]);
    setSaved(null);
    setBusy(true);
    const r = await changeParametersJob(projectId, d.values, (p) => setStatus(STAGE_LABEL[p.stage] ?? p.stage), undefined, undefined, abort.current?.signal);
    setBusy(false);
    setStatus(null);
    if (!r.ok) return setErrors([r.message, ...r.issues.map((i) => i.message)]);
    setIssues(r.issues ?? []);
    setSaved(r.version ?? null);
    await load();
    onChanged();
  }

  const notice = legacyNotice(legacy, projectId);
  if (!loaded) return errors.length ? <p role="alert" className={styles.error}>{errors[0]}</p> : <p role="status">Loading…</p>;
  return (
    <section aria-label="Project parameters">
      <h3>Project parameters</h3>
      {notice && (
        <p role="alert" className={styles.error}>
          {notice.text} <Link href={notice.href}>{notice.action}</Link>
        </p>
      )}
      <p><small>Values you have not set are defaults for the building type. Change a value and save: every floor is rebuilt as a new version. Clear a field to go back to the default.</small></p>
      {errors.map((e) => <p key={e} role="alert" className={styles.error}>{e}</p>)}
      <ParamTable names={ESSENTIAL} loaded={loaded} text={text} setText={setText} onPick={(k) => setPicked((p) => [...p, k])} disabled={readOnly || busy} />
      {OTHER(loaded).length > 0 && (
        <details>
          <summary title="Slab, stairs, windows, lintel and railings">More parameters ({OTHER(loaded).length})</summary>
          <ParamTable names={OTHER(loaded)} loaded={loaded} text={text} setText={setText} onPick={(k) => setPicked((p) => [...p, k])} disabled={readOnly || busy} />
        </details>
      )}
      {readOnly ? <p>Only editors and the owner can change parameters.</p> : <button type="button" disabled={busy || legacy.length > 0} title={legacy.length > 0 ? "Add the older floors again first (see the note above)" : undefined} onClick={save}>Save and regenerate</button>}
      {status && <p role="status">{status}…</p>}
      {saved !== null && <p role="status"><Icon name="check" className="draw-check" /> Regenerated every floor as version {saved}. Open the viewer to see the new model.</p>}
      {issues.length > 0 && <IssueList issues={issues} />}
    </section>
  );
}
