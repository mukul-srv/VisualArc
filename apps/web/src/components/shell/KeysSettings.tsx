"use client";

import { useState, type KeyboardEvent } from "react";
import { keyHint } from "../../lib/commands";
import { applyOverrides, bindingProblem, resetBinding, toBinding, type Overrides } from "../../lib/keys";

/** Rebind the registry's commands. "Change" listens for the next combination; Tab and Esc leave without changing. */
export function KeysSettings({ overrides, onChange }: { overrides: Overrides; onChange: (o: Overrides) => void }) {
  const [recording, setRecording] = useState<string | null>(null);
  const [problem, setProblem] = useState<{ id: string; text: string } | null>(null);

  const onKeyDown = (e: KeyboardEvent, id: string) => {
    if (recording !== id) return;
    if (e.key === "Tab") return setRecording(null);
    e.preventDefault(); // the shell and the browser must not act on what is being recorded
    if (e.key === "Escape") return setRecording(null);
    const binding = toBinding(e.nativeEvent);
    if (!binding) return;
    const text = bindingProblem(id, binding, overrides);
    if (text) return setProblem({ id, text });
    setProblem(null);
    setRecording(null);
    onChange({ ...overrides, [id]: binding });
  };

  return (
    <section aria-label="Keyboard shortcuts" style={{ padding: 16, maxWidth: 640 }}>
      <h1>Keyboard shortcuts</h1>
      <p>Saved in this browser for your account. Press Change, then the new combination; Esc cancels.</p>
      <button type="button" disabled={Object.keys(overrides).length === 0} onClick={() => { onChange({}); setProblem(null); }}>Reset all shortcuts</button>
      <ul style={{ listStyle: "none", padding: 0, marginTop: 12 }}>
        {applyOverrides(overrides).map((c) => (
          <li key={c.id} aria-label={c.title} style={{ display: "flex", flexWrap: "wrap", gap: 8, alignItems: "center", padding: "2px 0", borderBottom: "1px solid var(--hair)" }}>
            <span style={{ flex: "1 1 12em" }}>{c.title}</span>
            <kbd>{[c.keybinding, ...(c.alsoKeys ?? [])].flatMap((k) => (k ? [keyHint(k)] : [])).join(", ") || "None"}</kbd>
            <button type="button" data-variant="ghost" data-size="s" aria-busy={recording === c.id || undefined} aria-label={recording === c.id ? `Press the new shortcut for ${c.title}` : `Change shortcut for ${c.title}`}
              onClick={(e) => { e.currentTarget.focus(); setRecording(c.id); setProblem(null); }} onKeyDown={(e) => onKeyDown(e, c.id)} onBlur={() => setRecording((r) => (r === c.id ? null : r))}>
              {recording === c.id ? "Press keys…" : "Change"}
            </button>
            {c.id in overrides && (
              <button type="button" data-variant="ghost" data-size="s" aria-label={`Reset shortcut for ${c.title}`}
                onClick={() => {
                  const r = resetBinding(c.id, overrides);
                  setProblem(r.problem ? { id: c.id, text: r.problem } : null);
                  if (!r.problem) onChange(r.overrides);
                }}>
                Reset
              </button>
            )}
            {problem?.id === c.id && <p role="alert" style={{ flexBasis: "100%", margin: 0 }}>{problem.text}</p>}
          </li>
        ))}
      </ul>
    </section>
  );
}
