"use client";

import { useState } from "react";
import type { Kind, Piece } from "../../lib/furnish";
import type { SwapOption } from "../../lib/furniture-edits";
import { HUNG } from "../../lib/furniture-place";
import { HELP } from "../../lib/help";
import { PROVENANCE_LABEL } from "../../lib/selection";
import Icon from "../Icon";

const ADDABLE: Kind[] = ["sofa", "armchair", "coffee-table", "tv-unit", "rug", "plant", "floor-lamp", "bed", "bedside", "wardrobe", "counter", "fridge", "dining-table", "chair", "sideboard", "toilet", "vanity", "shower", "desk", "bookcase", "console", "stool", "island", "bench", "side-table", "shelving", "boxes", "wall-cabinet", "art", "curtain"];
const name = (k: string) => k.replace("-", " ");
const key = (o: { kind: string; model?: string | null }) => `${o.kind}|${o.model ?? ""}`;

type Props = {
  piece: { kind: Kind; model?: string; source: Piece["source"]; rotDeg: number } | null; // the selected piece
  inRoom: boolean; // a room is known (selected piece or a tapped floor): Add and Reset room apply
  canUndo: boolean;
  swap: SwapOption[];
  onTurn: (deg: number) => void; // a step from the current turn
  onAngle: (deg: number) => void; // an absolute turn
  onSwap: (o: SwapOption) => void;
  onDelete: () => void;
  onAdd: (kind: Kind) => void;
  onReset: () => void;
  onUndo: () => void;
};

/** The small in-place bar for the furniture of the shown floor. Its controls act on the selected piece, or on the room. */
export function FurnitureBar(p: Props) {
  const [draft, setDraft] = useState<number | null>(null);
  const angle = draft ?? p.piece?.rotDeg ?? 0;
  const commit = () => {
    if (draft !== null) p.onAngle(draft);
    setDraft(null);
  };
  return (
    <div role="toolbar" aria-label="Edit furniture" className="glass furn-bar">
      {p.piece && (
        <>
          <span className="furn-name" title={`Placement: ${PROVENANCE_LABEL[p.piece.source]}. ${HELP.furnitureEdit}`}>{name(p.piece.kind)}</span>
          {!HUNG.includes(p.piece.kind) && ( // flat on its wall: there is nothing to turn
            <>
            <button type="button" data-variant="ghost" aria-label="Turn left 90 degrees" title="Turn left 90°" onClick={() => p.onTurn(90)}>↶</button>
            <button type="button" data-variant="ghost" aria-label="Turn right 90 degrees" title="Turn right 90°" onClick={() => p.onTurn(-90)}>↷</button>
            <input type="range" min={0} max={359} step={1} aria-label="Turn" title="Turn freely" value={angle} onChange={(e) => setDraft(Number(e.target.value))} onPointerUp={commit} onKeyUp={commit} onBlur={commit} />
            </>
          )}
          <select aria-label="Swap piece" title="Swap for another" value={key({ kind: p.piece.kind, model: p.piece.model })} onChange={(e) => p.onSwap(p.swap.find((o) => key(o) === e.target.value)!)}>
            {p.swap.map((o) => <option key={key(o)} value={key(o)}>{o.label}</option>)}
            {!p.swap.some((o) => key(o) === key({ kind: p.piece!.kind, model: p.piece!.model })) && <option value={key({ kind: p.piece.kind, model: p.piece.model })}>{name(p.piece.kind)}</option>}
          </select>
          <button type="button" data-variant="ghost" aria-label="Delete piece" title="Delete" onClick={p.onDelete}><Icon name="trash" /></button>
        </>
      )}
      {p.inRoom && (
        <>
          <select aria-label="Add a piece to this room" title="Add to this room" value="" onChange={(e) => e.target.value && p.onAdd(e.target.value as Kind)}>
            <option value="">Add…</option>
            {ADDABLE.map((k) => <option key={k} value={k}>{name(k)}</option>)}
          </select>
          <button type="button" data-variant="ghost" aria-label="Reset room" title="Reset room: undo every edit in it" onClick={p.onReset}><Icon name="reset" /></button>
        </>
      )}
      <button type="button" data-variant="ghost" aria-label="Undo furniture edit" title="Undo" disabled={!p.canUndo} onClick={p.onUndo}><Icon name="undo" /></button>
    </div>
  );
}
