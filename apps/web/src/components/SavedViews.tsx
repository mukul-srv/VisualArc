"use client";

import { useState } from "react";
import type { Viewpoint } from "../lib/viewpoints";

type Props = {
  views: Viewpoint[];
  floorName: (id: string) => string | null; // null when the building has one floor
  walking: boolean;
  canEdit: boolean;
  onGo: (view: Viewpoint) => void;
  onSave: (name: string) => Promise<boolean>;
  onDelete: (view: Viewpoint) => void;
};

export function SavedViews({ views, floorName, walking, canEdit, onGo, onSave, onDelete }: Props) {
  const [name, setName] = useState("");
  const [saving, setSaving] = useState(false);
  if (!canEdit && !views.length) return null;
  return (
    <details className="vm-sub viewer-tour" aria-label="Saved views">
      <summary>Saved views ({views.length})</summary>
      {canEdit && walking && (
        <form
          onSubmit={(e) => {
            e.preventDefault();
            if (!name.trim()) return;
            setSaving(true);
            void onSave(name.trim()).then((ok) => {
              setSaving(false);
              if (ok) setName("");
            });
          }}
        >
          <input aria-label="View name" placeholder="View name" required maxLength={60} value={name} onChange={(e) => setName(e.target.value)} />{" "}
          <button type="submit" disabled={saving}>Save view</button>
        </form>
      )}
      {canEdit && !walking && <p>Walk to save a view.</p>}
      <ul>
        {views.map((v) => (
          <li key={v.id}>
            <span>
              {v.name}
              {floorName(v.floor_id) && ` (${floorName(v.floor_id)})`}
            </span>
            <button type="button" aria-label={`Go to ${v.name}`} onClick={() => onGo(v)}>Go</button>
            {canEdit && <button type="button" aria-label={`Delete view ${v.name}`} onClick={() => onDelete(v)}>Delete</button>}
          </li>
        ))}
      </ul>
    </details>
  );
}
