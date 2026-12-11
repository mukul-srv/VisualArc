import { limitedNote, skippedNote } from "../../lib/furnish";
import { droppedNote } from "../../lib/furniture-edits";
import { PROVENANCE_LABEL } from "../../lib/selection";
import type { Floor } from "../../lib/project";

type Notes = { surroundings: boolean; staged: number; skipped: number; limited: number; untrimmed: number; droppedEdits?: number };

/** What the viewer assumed or added by rule, one sentence each. Nothing here is from the user's drawing. */
export function viewerNotes(n: Notes): string[] {
  return [
    "Drag to look around. Walk: W A S D to move; on a touch screen, use the stick.",
    ...(n.surroundings ? ["Surroundings (lawn, path, garden wall, trees) are an illustration by rule around the building, not from your drawing. The Accuracy look hides them."] : []),
    ...(n.staged
      ? [
          "Furniture, skirting, door and window casings and default finishes (floor by room name, wall and ceiling colour by style) are staged by rule, not from your drawing; your own material choices win.",
          ...(n.skipped ? [skippedNote(n.skipped)] : []),
          ...(n.limited ? [limitedNote(n.limited)] : []),
          ...(n.droppedEdits ? [droppedNote(n.droppedEdits)] : []),
          ...(n.untrimmed ? [`Openings without trim (wall thickness unknown): ${n.untrimmed}.`] : []),
        ]
      : []),
  ];
}

/** The Model info popover: size, floors with where their height comes from, and the by-rule notes. */
export function ModelInfo({ dims, floors, notes, onSheet }: { dims: string | null; floors: Floor[]; notes: string[]; onSheet: () => void }) {
  return (
    <div className="model-info">
      {dims && <p className="model-dims">{dims}</p>}
      {floors.length > 0 && (
        <ul aria-label="Levels">
          {floors.map((f) => (
            <li key={f.id}>
              <span>{f.name}</span>
              <span>
                {Number(f.elevation.value.toFixed(3))} mm <small>[{PROVENANCE_LABEL[f.elevation.source]}]</small>
              </span>
            </li>
          ))}
        </ul>
      )}
      {notes.map((t) => <p key={t} className="share-quiet">{t}</p>)}
      <button type="button" data-variant="ghost" data-size="s" data-close onClick={onSheet}>Open model sheet</button>
    </div>
  );
}
