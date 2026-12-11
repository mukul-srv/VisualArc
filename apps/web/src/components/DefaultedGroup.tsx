"use client";

import { useState } from "react";
import { typedValues, type Defaulted, type ParameterValues } from "../lib/defaulted";
import { Hint } from "./Hint";

type Props = {
  data: Defaulted;
  scale: string | null; // how the scale was read, when the user did not set it
  canEdit: boolean;
  busy: boolean;
  error: string | null;
  open: boolean;
  onToggle: (open: boolean) => void;
  onScale: () => void;
  onSave: (values: ParameterValues) => void;
};

/** The values the drawing did not give, each editable in place; one save is one version. */
export function DefaultedGroup({ data, scale, canEdit, busy, error, open, onToggle, onScale, onSave }: Props) {
  const [text, setText] = useState<Record<string, string>>({});
  const [invalid, setInvalid] = useState<string | null>(null);
  const fields = [
    ...data.heights.map((h) => ({ id: h.key as string, label: h.label, value: h.value })),
    ...data.elevations.map((e) => ({ id: e.floorId, label: `${e.name} elevation`, value: e.value })),
  ];
  const total = fields.length + (scale ? 1 : 0);
  if (!total) return null;
  return (
    <details className="defaulted" open={open} onToggle={(e) => onToggle((e.target as HTMLDetailsElement).open)}>
      <summary>Defaulted ({total})</summary>
      <form noValidate onSubmit={(e) => {
        e.preventDefault();
        const r = typedValues(data, text);
        setInvalid(r.ok ? null : r.error);
        if (r.ok && Object.keys(r.values).length) onSave(r.values);
      }}>
        {scale && (
          <div className="defaulted-row">
            <span>Scale</span>
            {canEdit ? <button type="button" data-variant="ghost" data-size="s" aria-label={`Set the scale (now ${scale})`} onClick={onScale}>{scale}</button> : <span>{scale}</span>}
          </div>
        )}
        {fields.map((f) => (
          <label key={f.id} className="defaulted-row">
            <span>{f.label}</span>
            {canEdit
              ? <span><input inputMode="decimal" aria-label={`${f.label}, mm`} placeholder={String(f.value)} value={text[f.id] ?? ""} disabled={busy} onChange={(e) => setText({ ...text, [f.id]: e.target.value })} /> mm</span>
              : <span>{f.value} mm</span>}
          </label>
        ))}
        {canEdit && fields.length > 0 && (
          <div className="defaulted-row">
            <Hint text="The drawing did not give these, so typical values were used. What you type is kept as yours and the model is rebuilt." />
            <button type="submit" data-size="s" disabled={busy || !fields.some((f) => text[f.id]?.trim())}>{busy ? "Saving…" : "Save values"}</button>
          </div>
        )}
        {(invalid ?? error) && <p role="alert" className="error-text">{invalid ?? error}</p>}
      </form>
    </details>
  );
}
