"use client";

import { useEffect, useRef, type KeyboardEvent, type ReactNode, type RefObject } from "react";
import type { BakeState, Light } from "../../lib/bake";
import { STYLES, type StyleId } from "../../lib/finishes";
import { HELP } from "../../lib/help";
import { QUALITY, QUALITY_IDS, type QualityId } from "../../lib/quality";
import Icon from "../Icon";
import type { IconName } from "../Sprite";
import { Pop } from "./Pop";

type Props = {
  walking: boolean;
  walkWait?: boolean; // model not loaded yet: Walk is disabled without text
  walkBlocked?: string | null; // why Walk cannot work for this model (it is then disabled)
  onWalk: () => void;
  top: boolean;
  onTop: () => void;
  roofPresent: boolean;
  roofOn: boolean;
  onRoof: () => void;
  ceilingPresent?: boolean;
  ceilingOn?: boolean;
  onCeiling?: () => void;
  cutOn?: boolean;
  onCut?: () => void;
  floorsUi?: ReactNode; // building view and floor switch of a multi-floor project
  staged?: number; // staged furniture pieces (0 = nothing to furnish)
  stagedOn?: boolean;
  onStaged?: () => void;
  style?: StyleId | null; // the staged look's palette; null: this quality preset shows none
  onStyle?: (s: StyleId) => void;
  furnishAs?: ReactNode;
  editBar?: ReactNode; // the furniture edit bar (selected piece or room), above the dock
  surroundingsOn?: boolean;
  onSurroundings?: () => void; // absent: no switch
  facadeOn?: boolean;
  onFacade?: () => void; // absent: the model has no facade parts
  bake?: BakeState; // server-baked light (absent or not enabled: nothing is shown)
  onBake?: () => void; // absent: this user may only look
  onLight?: (l: Light) => void;
  onLighting: () => void; // open the model sheet at the sun and lights
  quality: QualityId;
  onQuality: (q: QualityId) => void;
  measuring: boolean;
  onMeasure: () => void;
  onTour?: () => void; // absent: no tour for this model, or one is running
  savedViews?: ReactNode;
  recording?: number | null; // seconds left while a clip records, null when idle
  onRecord?: () => void;
  onRender?: () => void;
  /** OBJ, IFC and room schedule download links and the GLB export (absent for local /models files, which have no API model). */
  exports?: { obj: string; ifc: string; csv: string; glb: () => void } | null;
};

// The shown dock's height (plus a gap) as --dock-clear on <html>, so job toasts stay above it. A hidden tab's dock
// (kept mounted) measures 0 and never takes the value from the shown one.
let owner: Element | null = null;
function useDockClearance(el: RefObject<HTMLDivElement | null>) {
  useEffect(() => {
    const node = el.current;
    if (!node) return;
    const root = document.documentElement;
    const ro = new ResizeObserver(() => {
      const h = node.offsetHeight;
      if (h > 0) {
        owner = node;
        root.style.setProperty("--dock-clear", `${h + 8}px`);
      } else if (owner === node) {
        owner = null;
        root.style.removeProperty("--dock-clear");
      }
    });
    ro.observe(node);
    return () => {
      ro.disconnect();
      if (owner === node) {
        owner = null;
        root.style.removeProperty("--dock-clear");
      }
    };
  }, [el]);
}

type ItemProps = { label: ReactNode; tip?: string; pressed?: boolean; disabled?: boolean; once?: boolean; onClick?: () => void };
/** `once`: an action rather than a switch, so its menu closes after it. */
const Item = ({ label, tip, pressed, disabled, once, onClick }: ItemProps) => (
  <button type="button" className="vm-item" data-variant="ghost" aria-pressed={pressed} disabled={disabled} title={tip} data-close={once || undefined} onClick={onClick}>
    <span>{label}</span>
  </button>
);

const Row = ({ label, tip, children }: { label: string; tip?: string; children: ReactNode }) => (
  <label className="vm-row" title={tip}>
    <span>{label}</span>
    {children}
  </label>
);

/** The one bottom-centre dock: Walk, then View, Furnish, Scene and Tools as small menus that open upward. Only what applies to
 *  the model appears. On a phone it is Walk, View, Scene and "More" (Furnish and Tools). Labels never change; the pressed
 *  state is aria-pressed. While walking the dock shrinks to Exit walk with View and Tools. */
export function Dock(p: Props) {
  const furnish = !!p.staged || !!p.furnishAs;
  const dock = useRef<HTMLDivElement>(null);
  useDockClearance(dock);

  const viewBody = (
    <>
      {p.roofPresent && <Item label="Roof" tip={HELP.roof} pressed={p.roofOn} onClick={p.onRoof} />}
      {p.ceilingPresent && <Item label="Ceiling" tip={HELP.ceiling} pressed={p.ceilingOn} disabled={!p.walking} onClick={p.onCeiling} />}
      {p.onCut && !p.roofPresent && <Item label="Cutaway" tip={HELP.cutaway} pressed={p.cutOn} disabled={p.walking} onClick={p.onCut} />}
      <Item label="Top-down" tip={HELP.topdown} pressed={p.top} disabled={p.walking} onClick={p.onTop} />
      {p.floorsUi}
    </>
  );
  const furnishBody = (
    <>
      {!!p.staged && <Item label="Furniture" tip={HELP.furniture} pressed={p.stagedOn} onClick={p.onStaged} />}
      {!!p.staged && p.stagedOn && p.style && (
        <Row label="Style" tip={HELP.style}>
          <select value={p.style} onChange={(e) => p.onStyle?.(e.target.value as StyleId)}>
            {Object.entries(STYLES).map(([id, s]) => <option key={id} value={id}>{s.label}</option>)}
          </select>
        </Row>
      )}
      {p.furnishAs}
    </>
  );
  const sceneBody = (
    <>
      {p.onSurroundings && <Item label="Surroundings" pressed={p.surroundingsOn} onClick={p.onSurroundings} />}
      {p.onFacade && <Item label="Facade" tip={HELP.facade} pressed={p.facadeOn} onClick={p.onFacade} />}
      {p.bake?.available && (
        <Row label="Light" tip={HELP.light}>
          <select value={p.bake.light} onChange={(e) => p.onLight?.(e.target.value as Light)}>
            <option value="day">Baked day</option>
            <option value="eve">Baked evening</option>
            <option value="live">Live</option>
          </select>
        </Row>
      )}
      {p.bake?.enabled && !p.bake.available && p.onBake && !!p.staged && p.stagedOn && p.style && (
        <Item label="Bake lighting" tip={HELP.bake} once disabled={!!p.bake.busy} onClick={p.onBake} />
      )}
      <Item label="Time of day and lights" tip={HELP.lighting} once onClick={p.onLighting} />
      <Row label="Quality" tip={HELP.quality}>
        <select value={p.quality} onChange={(e) => p.onQuality(e.target.value as QualityId)}>
          {QUALITY_IDS.map((q) => <option key={q} value={q}>{QUALITY[q].label}</option>)}
        </select>
      </Row>
      {p.quality === "accuracy" && <p className="vm-note">Accuracy: flat look, no textures, shadows, reflections or added lights.</p>}
    </>
  );
  const toolsBody = (
    <>
      <Item label="Measure" tip={HELP.measure} pressed={p.measuring} disabled={p.walking} onClick={p.onMeasure} />
      {p.onTour && <Item label="Start tour" tip={HELP.tour} once onClick={p.onTour} />}
      {p.savedViews}
      {p.onRecord && <Item label={<>Record 20 s{p.recording != null && <> · {p.recording} s</>}</>} tip={HELP.record} pressed={p.recording != null} once onClick={p.onRecord} />}
      {p.onRender && <Item label="Render / screenshot…" tip={HELP.render} once disabled={p.walking} onClick={p.onRender} />}
      {p.exports && (
        <>
          <a data-button className="vm-item" href={p.exports.obj} download title={HELP.exportObj}><span>Export OBJ</span></a>
          <a data-button className="vm-item" href={p.exports.ifc} download title={HELP.exportIfc}><span>Export IFC</span></a>
          <Item label="Export GLB" tip={HELP.exportGlb} once onClick={p.exports.glb} />
          <a data-button className="vm-item" href={p.exports.csv} download title={HELP.exportCsv}><span>Export room areas</span></a>
        </>
      )}
    </>
  );

  const menu = (label: string, icon: IconName, body: ReactNode) => (
    <Pop key={label} label={label} placement="up" align="center" trigger={<><Icon name={icon} /><span>{label}</span></>} triggerProps={{ "data-variant": "ghost", "data-dock": true }}>
      {body}
    </Pop>
  );
  const more = (
    <>
      {furnish && <p className="vm-head">Furnish</p>}
      {furnish && furnishBody}
      <p className="vm-head">Tools</p>
      {toolsBody}
    </>
  );

  // Left and Right move between the dock's buttons
  const roving = (e: KeyboardEvent<HTMLDivElement>) => {
    const t = e.target as HTMLElement;
    if (!t.matches("[data-dock]") || (e.key !== "ArrowLeft" && e.key !== "ArrowRight")) return;
    const all = [...e.currentTarget.querySelectorAll<HTMLElement>("button[data-dock]:not(:disabled)")];
    const next = all[(all.indexOf(t) + (e.key === "ArrowRight" ? 1 : -1) + all.length) % all.length];
    e.preventDefault();
    next?.focus();
  };

  return (
    <div ref={dock} className="viewer-dock" data-walking={p.walking || undefined}>
      {!p.walking && p.editBar}
      <div role="toolbar" aria-label="Viewer tools" className="glass viewer-bar" onKeyDown={roving}>
        {p.walking ? (
          <button type="button" className="walk-exit" data-dock data-variant="ghost" onClick={p.onWalk}>Exit walk</button>
        ) : (
          <button type="button" className="walk-go" data-dock data-variant="ghost" disabled={!!p.walkBlocked || !!p.walkWait} title={HELP.walk} onClick={p.onWalk}>
            <Icon name="walk" />
            <span>Walk</span>
          </button>
        )}
        {p.roofPresent && p.onCut && !p.walking && ( // the house opens with its roof on: one tap looks in
          <button type="button" data-dock data-variant="ghost" aria-pressed={p.cutOn || !p.roofOn} title={HELP.inside} onClick={p.onCut}>
            <Icon name="roof" />
            <span>Inside</span>
          </button>
        )}
        {menu("View", "eye", viewBody)}
        {!p.walking && menu("Scene", "sun", sceneBody)}
        {menu("More", "more", more)}
      </div>
    </div>
  );
}
