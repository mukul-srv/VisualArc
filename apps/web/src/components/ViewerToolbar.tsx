import type { ReactNode } from "react";
import type { BakeState, Light } from "../lib/bake";
import { STYLES, type StyleId } from "../lib/finishes";
import { limitedNote, skippedNote } from "../lib/furnish";
import { HELP } from "../lib/help";
import { HelpLine, useHelp } from "./HelpLine";
import { Hint } from "./Hint";

type Props = {
  walking: boolean;
  walkWait?: boolean; // model not loaded yet: Walk is disabled without text
  walkBlocked?: string | null; // why Walk cannot work for this model (it is then disabled)
  top: boolean;
  measuring: boolean;
  roofPresent: boolean;
  roofOn: boolean;
  ceilingPresent?: boolean;
  ceilingOn?: boolean;
  onCeiling?: () => void;
  staged?: number; // staged furniture pieces (0 = none to show)
  stagedOn?: boolean;
  skipped?: number; // rooms the furniture rules left empty (name not recognised)
  limited?: number; // staged pieces lowered or left out because the walls are low
  onStaged?: () => void;
  untrimmed?: number; // openings the staged trim left out (wall thickness unknown)
  style?: StyleId | null; // the staged look's palette; null: this quality preset shows none
  onStyle?: (s: StyleId) => void;
  bake?: BakeState; // server-baked light (absent or not enabled: nothing is shown)
  onBake?: () => void; // absent: this user may only look
  onLight?: (l: Light) => void;
  cutOn?: boolean;
  onCut?: () => void;
  onWalk: () => void;
  recording?: number | null; // seconds left while a clip records, null when idle
  recordNote?: string;
  onRecord?: () => void;
  onRoof: () => void;
  onTop: () => void;
  onMeasure: () => void;
  surroundingsOn?: boolean;
  onSurroundings?: () => void; // absent: no switch
  facadeOn?: boolean;
  onFacade?: () => void; // absent: the model has no facade parts
  /** OBJ and IFC download links (absent for local /models files, which have no API model). */
  exports?: { obj: string; ifc: string } | null;
  children?: ReactNode; // shown under the tools, also on narrow screens (the notes are hidden there)
};

/** The viewer's essentials are always visible: walk and roof (when the model has one). The less
 *  common tools (top-down plan, measuring) sit under More. Labels never change; the pressed state is
 *  aria-pressed. What a tool does is shown as text on hover and on keyboard focus. */
export function ViewerToolbar(p: Props) {
  const { help, about } = useHelp();
  return (
    <div>
      <div role="toolbar" aria-label="Viewer tools" className="glass viewer-tools">
        <button onClick={p.onWalk} aria-pressed={p.walking} disabled={!!p.walkBlocked || !!p.walkWait} {...about(HELP.walk)}>Walk</button>
        {p.onRecord && (
          <button onClick={p.onRecord} aria-pressed={p.recording != null} {...about(HELP.record)}>
            Record 20 s{p.recording != null && <span aria-hidden> · {p.recording} s</span>}
          </button>
        )}
        {p.roofPresent && (
          <button onClick={p.onRoof} aria-pressed={p.roofOn} {...about(HELP.roof)}>Roof</button>
        )}
        {p.ceilingPresent && (
          <button onClick={p.onCeiling} aria-pressed={p.ceilingOn} disabled={!p.walking} {...about(HELP.ceiling)}>Ceiling</button>
        )}
        {!!p.staged && (
          <button onClick={p.onStaged} aria-pressed={p.stagedOn} {...about(HELP.furniture)}>Furniture (staged)</button>
        )}
        {!!p.staged && p.stagedOn && p.style && (
          <label {...about(HELP.style)}>
            Style{" "}
            <select value={p.style} onChange={(e) => p.onStyle?.(e.target.value as StyleId)}>
              {Object.entries(STYLES).map(([id, s]) => <option key={id} value={id}>{s.label}</option>)}
            </select>
          </label>
        )}
        {p.bake?.available && (
          <label {...about(HELP.light)}>
            Light{" "}
            <select value={p.bake.light} onChange={(e) => p.onLight?.(e.target.value as Light)}>
              <option value="day">Baked day</option>
              <option value="eve">Baked evening</option>
              <option value="live">Live</option>
            </select>
          </label>
        )}
        {p.bake?.enabled && !p.bake.available && p.onBake && !!p.staged && p.stagedOn && p.style && (
          <button onClick={p.onBake} disabled={!!p.bake.busy} {...about(HELP.bake)}>Bake lighting</button>
        )}
        {p.onCut && (
          <button onClick={p.onCut} aria-pressed={p.cutOn} disabled={p.walking} {...about(HELP.cutaway)}>Cutaway</button>
        )}
        <details>
          <summary {...about(HELP.more)}>More</summary>
          <div style={{ display: "flex", gap: 6, marginTop: 4 }}>
            <button disabled={p.walking} onClick={p.onTop} aria-pressed={p.top} {...about(HELP.topdown)}>Top-down</button>
            <button disabled={p.walking} onClick={p.onMeasure} aria-pressed={p.measuring} {...about(HELP.measure)}>Measure</button>
            {p.onSurroundings && <button onClick={p.onSurroundings} aria-pressed={p.surroundingsOn}>Surroundings</button>}
            {p.onFacade && <button onClick={p.onFacade} aria-pressed={p.facadeOn} {...about(HELP.facade)}>Facade</button>}
            {p.exports && <a data-button href={p.exports.obj} download {...about(HELP.exportObj)}>Export OBJ</a>}
            {p.exports && <a data-button href={p.exports.ifc} download {...about(HELP.exportIfc)}>Export IFC</a>}
          </div>
        </details>
      </div>
      <HelpLine text={help} />
      {p.children}
      {p.bake && (p.bake.busy || p.bake.note) && <p role="status" className="glass viewer-note">{p.bake.busy ?? p.bake.note}</p>}
      <small role="status">{p.recordNote}</small>
      {p.walkBlocked && <small role="note">{p.walkBlocked}</small>}
      <Hint text={[
        "Drag to look around. Walk: use W A S D to move. On a touch screen, use the on-screen stick. While walking, tap or click the floor to go there.",
        ...(p.onSurroundings ? ["Surroundings (lawn, path, garden wall, trees) are an illustration by rule around the building, not from your drawing. The Accuracy look hides them."] : []),
        ...(p.staged ? [
          "Furniture, skirting, door and window casings and default finishes (floor by room name, wall and ceiling colour by style) are staged by rule, not from your drawing; your own material choices win.",
          ...(p.skipped ? [skippedNote(p.skipped)] : []),
          ...(p.limited ? [limitedNote(p.limited)] : []),
          ...(p.untrimmed ? [`Openings without trim (wall thickness unknown): ${p.untrimmed}.`] : []),
        ] : []),
      ].join(" ")} />
    </div>
  );
}
