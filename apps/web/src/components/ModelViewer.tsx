"use client";

import { wakeOnAssets } from "../lib/asset-wake";
import { needsFrame } from "../lib/frame-gate";
import { orbitKey } from "../lib/orbit-keys";
import { fetchCanonical } from "../lib/canonical";
import { BuildMark } from "./PlanLoader";
import { disposeModel } from "../lib/dispose-model";
import { disposeCopy, highlightCopy } from "../lib/highlight-material";
import { loadFloors } from "../lib/load-floors";
import { useCallback, useEffect, useRef, useState } from "react";
import * as THREE from "three";
import { GLTFLoader } from "three/examples/jsm/loaders/GLTFLoader.js";
import { OrbitControls } from "three/examples/jsm/controls/OrbitControls.js";
import { facadeSize, hasFacade, paintFacade, setFacadeVisible } from "@/lib/facade-paint";
import { buildFloorFinishes, defaultMaterials, paintRoof, paintStaged, STYLES, userChoseFloor, type StyleId } from "@/lib/finishes";
import { dressDoors, setDoorLook } from "../lib/door-decor";
import { buildRoofDecor, type Level } from "../lib/roof-decor";
import { buildTrim } from "@/lib/trim";
import { buildCeiling, ceilingY, LAMP_DROP, lampAt } from "@/lib/ceiling";
import { createBaker, NO_BAKE, selfLight, type Baker, type BakeState, type Light } from "@/lib/bake";
import { applyCutaway, CUT_M, cutHeight, cutPlane } from "@/lib/cutaway";
import { buildFurniture, disposeFurniture, floorTop, furnished, updateFurniture } from "@/lib/furniture";
import { arriving, type FloorIn, type Piece, type Pt, type RoomIn, type RoomType } from "@/lib/furnish";
import { createChoices, putFurnishAs, withChoices, type FurnishMap } from "@/lib/furnish-as";
import { FurnishAs, type EmptyRoom } from "@/components/FurnishAs";
import { createFurnitureEdits, inRoom, innerPoint, newPieceId, pushOp, putFurniture, resetRoom, swapOptions, undoOp, type FurnitureOp } from "@/lib/furniture-edits";
import { loadedIndex, loadIndex, type Entry } from "@/lib/furniture-models";
import { createPieceEditor, type Selected } from "@/lib/piece-editor";
import { FurnitureBar } from "@/components/viewer/FurnitureBar";
import { canonicalUrl, exportUrl, getProject, glbUrl, isGenerationId } from "@/lib/api";
import { getBuilding, sameBuilding, type Building } from "@/lib/building";
import { floorAtHeight, floorState, GAP, manifestBuilding, placements, type View } from "@/lib/building-view";
import { setGhost } from "@/lib/ghost";
import { BuildingControls, BuildingStats } from "@/components/BuildingControls";
import { emitOpenInspector, onProjectsChanged } from "@/lib/shell-events";
import { useCompact } from "./viewer/Pop";
import { hrefs } from "@/lib/tabs";
import { parseManifest, pickFloor, sortFloors, viewerUrl, type Floor, type Manifest } from "@/lib/project";
import { resolveStem } from "@/lib/model-stem";
import { recentGenerations } from "@/lib/projects";
import { ViewerNav } from "@/components/ViewerNav";
import { canonicalCheck, type CheckState } from "@/lib/findings";
import { MetadataPanel } from "@/components/MetadataPanel";
import { ProvenancePanel, useCanonical } from "@/components/ProvenancePanel";
import { MaterialPicker } from "@/components/MaterialPicker";
import { applyMaterials, LIBRARY, materialKey, putMaterials, textureCache, type MaterialMap } from "@/lib/materials";
import { RoomList } from "@/components/RoomList";
import { Dock } from "@/components/viewer/Dock";
import { ModelInfo, viewerNotes } from "@/components/viewer/ModelInfo";
import { TopBar } from "@/components/viewer/TopBar";
import Icon from "@/components/Icon";
import { orbitLimits, planFrustum } from "@/lib/camera";
import { openingFrame, pickElement } from "@/lib/pick";
import { createFpsMeter, createWalker, walkFov } from "@/lib/walk-controller";
import { animate as animateDoors, canClose, DOOR, distanceToOpening, doorFor, nearestDoor, toggle as toggleDoor, whyNoToggle, type Door } from "@/lib/doors";
import { groundLevel } from "@/lib/ground";
import { createSurroundings, exteriorDoors } from "@/lib/surroundings";
import { hasCeiling, hasRoof, setCeilingVisible, setRoofVisible } from "@/lib/roof";
import { createTapGate, isDoubleTap, type Tap } from "@/lib/tap";
import { WalkStick } from "@/components/WalkStick";
import { TourControls, type TourUi } from "@/components/TourControls";
import { worldTour, type WorldTour } from "@/lib/tour-view";
import type { TourFloor } from "@/lib/tour";
import { SavedViews } from "@/components/SavedViews";
import { addViewpoint, createViews, deleteViewpoint, type Viewpoint } from "@/lib/viewpoints";
import { WALK } from "@/lib/walk";
import { LAMP, setWalkFill, WALK_FILL } from "@/lib/lighting";
import Link from "next/link";
import { ProvenanceNote } from "@/components/ProvenanceNote";
import { ActiveOnly, InspectorPortal, useInShell, useSaveModel, useTabAnchor, useTabCrumbs, useTabElement, useTabMissing, useTabTitle } from "@/components/shell/slots";
import { LightingPanel } from "@/components/LightingPanel";
import { createFrameBudget, DEFAULT_QUALITY, QUALITY, startQuality, stepDown, type QualityId } from "@/lib/quality";
import { applyWarmPalette } from "@/lib/warm-palette";
import { mountFloor } from "@/lib/mount-floor";
import { addRelief, OUTLINE_LAYER, setReliefVisible } from "@/lib/relief";
import { getPlanOverlay } from "@/lib/overlay";
import { createRig } from "@/lib/rig";
import { IDLE_RENDER, RenderPanel, type RenderState } from "@/components/RenderPanel";
import { beginStill, maxRenderDim, type Still } from "@/lib/render-gl";
import { cancelToken, CANCELLED } from "@/lib/pathtrace";
import { clampTrace, DEFAULT_TRACE, outputSize, stillName, type ResolutionId, type TraceSettings } from "@/lib/render-settings";
import { daylight, sunDirection, sunPosition } from "@/lib/solar";
import { NO_LIGHTING, putLighting, type SiteLighting } from "@/lib/site-lighting";
import { CEILING_LAYER, modelBox, spawnPoint } from "@/lib/walk";
import { measure, snapPoint, type Measurement, type SnapKind } from "@/lib/measure";
import { describeElement, describeOpening, describeRoom, m2, PROVENANCE_LABEL, type ElementData, type OpeningData, type Panel, type RoomData } from "@/lib/selection";
import { themeColor } from "@/lib/theme-color";
import { downloadGlb } from "@/lib/export-glb";
import { downloadClip, MAX_MS, recordCanvas } from "@/lib/record-clip";
import "@/styles/viewer.css";

// Viewer only renders. GLB is already metres, Y-up (ADR-001); no unit/axis fixes here.

export type ModelViewerParams = {
  project: string | null;
  floor: string | null;
  version: string | null;
  generation: string | null;
  model: string | null;
  share: string | null;
};

// `embedded`: shown inside a shell tab (fills its positioned parent, leaves the URL alone) instead of the standalone full-screen page.
export function ModelViewer({ params, active = true, focused = true, embedded = false, onClose }: { params: ModelViewerParams; active?: boolean; focused?: boolean; embedded?: boolean; onClose?: () => void }) {
  const [retry, setRetry] = useState(0); // "Retry" after a failed load resolves the model again
  const saveModel = useSaveModel();
  const compact = useCompact(); // a phone has no inspector on screen: the measurement shows over the scene
  const inShell = useInShell(); // in the shell the side panels render into its inspector, not over the scene
  const glCanvas = useRef<HTMLCanvasElement | null>(null);
  const embeddedRef = useRef(embedded);
  const paramsRef = useRef(params);
  const activeRef = useRef(active);
  const setLoop = useRef<(on: boolean) => void>(() => {});
  const wasHidden = useRef(false);
  const rebuilds = useRef<number[]>([]); // times of automatic rebuilds after a lost context
  const lost = useRef(false); // the WebGL context was lost while hidden: rebuild when shown
  const onActive = useRef<() => void>(() => {});
  useEffect(() => {
    activeRef.current = active;
    setLoop.current(active); // an inactive tab stops rendering; it resumes when active again
    if (active) onActive.current();
  }, [active]);
  // in a split two viewers can be on screen: only the focused one takes walk and Esc keys
  const wakeRef = useRef<() => void>(() => {}); // draws the next frames: any React change may have changed the scene
  useEffect(() => { wakeRef.current(); }); // after every render: state, props and the sun tick all reach the scene
  const focusedRef = useRef(focused);
  const releaseKeys = useRef<() => void>(() => {});
  useEffect(() => {
    focusedRef.current = focused;
    if (!focused) releaseKeys.current(); // a held key must not keep walking
  }, [focused]);
  useEffect(() => {
    if (!active) releaseKeys.current();
  }, [active]);
  const fpsEl = useRef<HTMLOutputElement>(null);
  const [showFps, setShowFps] = useState(false); // ?fps
  useEffect(() => queueMicrotask(() => setShowFps(new URLSearchParams(window.location.search).has("fps"))), []);
  const walkStick = useRef<(x: number, y: number) => void>(() => {});
  const moveStick = useCallback((x: number, y: number) => walkStick.current(x, y), []);

  const mount = useRef<HTMLDivElement>(null);
  const setTop = useRef<(top: boolean) => void>(() => {});
  const toggleWalk = useRef<() => void>(() => {});
  const [walking, setWalking] = useState(false);
  const [tour, setTour] = useState<TourUi | null>(null);
  const tourApi = useRef({ start() {}, pause() {}, resume() {}, stop() {}, jump(stop: number) { void stop; } });
  const [top, setTopState] = useState(false);
  const [status, setStatus] = useState("loading…");
  const [dims, setDims] = useState<string | null>(null); // "w x d, h tall" once the model has loaded (the status line adds the name)
  const [noGl, setNoGl] = useState(false);
  const [gpuReset, setGpuReset] = useState(false); // noGl because the context kept dying, not because WebGL is missing
  const [attempt, setAttempt] = useState(0); // "Try again" after a WebGL failure rebuilds the scene
  const [progress, setProgress] = useState<number | null>(null);
  const [walkable, setWalkable] = useState<boolean | null>(null); // null: model still loading (Walk calmly disabled, no text); false: no floor outline, disabled with a reason
  const [missing, setMissing] = useState(false); // the id is malformed or the API says 404: "not found", other errors show their reason
  const [panel, setPanel] = useState<Panel | null>(null);
  const [rooms, setRooms] = useState<RoomData[]>([]);
  const [panelFloor, setPanelFloor] = useState<string | null>(null); // the floor of the selection shown in `panel`
  // the room list's selection; it counts only while its own panel is the one shown (any other pick replaces the panel)
  const [pickedRoom, setPickedRoom] = useState<{ panel: Panel; name: string; floor: string | null } | null>(null);
  const [roofPresent, setRoofPresent] = useState(false);
  const [roofOn, setRoofOn] = useState(true);
  const [ceilingPresent, setCeilingPresent] = useState(false);
  const [ceilingOn, setCeilingOn] = useState(true);
  const setCeiling = useRef<(on: boolean) => void>(() => {});
  const [staged, setStaged] = useState(0); // pieces of staged furniture (inferred by rule, never from the drawing)
  const [stagedLimited, setStagedLimited] = useState(0); // pieces lowered or left out under low walls
  const [stagedSkipped, setStagedSkipped] = useState(0); // rooms left empty: their name is not one the rules know
  const [stagedOn, setStagedOn] = useState(true);
  const [trimSkipped, setTrimSkipped] = useState(0); // openings left without trim: their wall has no known thickness
  const setStagedVisible = useRef<(on: boolean) => void>(() => {});
  const [emptyRooms, setEmptyRooms] = useState<Record<string, EmptyRoom[]>>({}); // per floor: rooms whose names say nothing
  const choicesRef = useRef<FurnishMap>({}); // "Furnish as" choices as shown (saved or on their way)
  const restage = useRef<() => void>(() => {});
  const [style, setStyle] = useState<StyleId>("warm"); // staged look only: session state, never saved
  const styleRef = useRef<StyleId>("warm");
  const restyle = useRef<() => void>(() => {});
  const [cutOn, setCutOn] = useState(false); // walls cut at door height so rooms read from above (on once staged furniture arrives; walking shows full height)
  const setCut = useRef<(on: boolean) => void>(() => {});
  const [surroundOn, setSurroundOn] = useState(true); // lawn, path, wall and trees around the building; off = the clean grid
  const surroundRef = useRef(true); // survives a reload of the scene
  const setSurround = useRef<(on: boolean) => void>(() => {});
  const [facadePresent, setFacadePresent] = useState(false);
  const [facadeOn, setFacadeOn] = useState(true); // plinth, wall finish, sills, lintels, reveals, step and canopy; off = plain walls
  const facadeRef = useRef(true); // survives a reload of the scene
  const setFacade = useRef<(on: boolean) => void>(() => {});
  const [bake, setBake] = useState<BakeState>(NO_BAKE);
  const baker = useRef<Baker | null>(null);
  const setRoof = useRef<(on: boolean) => void>(() => {});
  const [hint, setHint] = useState<string | null>(null); // a short message, e.g. why a door does not open
  const [chosen, setChosen] = useState<FurnishMap>({});
  const [saved, setViewpoints] = useState<Viewpoint[]>([]);
  const [views] = useState(() => createViews(setViewpoints, (message) => setHint(`Saved views: ${message}`)));
  const goView = useRef<(v: Viewpoint) => void>(() => {});
  const showFloor = useRef<(id: string) => void>(() => {});
  const pose = useRef<() => Omit<Viewpoint, "id" | "name"> | null>(() => null);
  const [choices] = useState(() => createChoices(setChosen, (message) => setHint(`Could not save the room type: ${message}`)));
  // furniture edits: each floor's ordered op list, shown at once and saved in order (lib/furniture-edits.ts)
  const [furniture, setFurniture] = useState<Record<string, FurnitureOp[]>>({});
  const furnitureRef = useRef<Record<string, FurnitureOp[]>>({});
  const [editsFor] = useState(() => {
    const by = new Map<string, ReturnType<typeof createFurnitureEdits>>();
    return (fid: string) => {
      let e = by.get(fid);
      if (!e) by.set(fid, (e = createFurnitureEdits((ops) => setFurniture((o) => ({ ...o, [fid]: ops })), (message) => setHint(`Could not save the furniture edit: ${message}`))));
      return e;
    };
  });
  const [droppedEdits, setDroppedEdits] = useState(0); // saved edits that no longer fit the plan (left out, never applied elsewhere)
  const [selPiece, setSelPiece] = useState<Selected | null>(null);
  const [roomCtx, setRoomCtx] = useState<{ floor: string; room: RoomIn } | null>(null); // the room under the last tap on a floor
  const pieceEditor = useRef<ReturnType<typeof createPieceEditor> | null>(null);
  const planRooms = useRef(new Map<string | null, RoomIn[]>());
  const allowEdit = useRef(false);
  const moveSelected = useRef<(sel: Selected, x: number, y: number, rot: number) => void>(() => {});
  const selectAfter = useRef<{ floor: string; id: string } | null>(null); // a piece just added: selected once its floor is rebuilt
  const [catalogue, setCatalogue] = useState<Entry[] | null>(null);
  useEffect(() => {
    void loadIndex().then((c) => {
      setCatalogue(c);
      restage.current(); // swaps to models can now be checked against the list
    });
  }, []);
  useEffect(() => {
    furnitureRef.current = furniture;
    restage.current();
  }, [furniture]);
  useEffect(() => {
    choicesRef.current = chosen;
    restage.current(); // floors whose rooms did not change are left alone
  }, [chosen]);
  const pinEl = useRef<HTMLParagraphElement>(null);
  const pinRoom = useRef<{ floor: string | null; x: number; y: number; elevationMm: number } | null>(null);
  const lowestMm = useRef<number | null>(null); // lowest floor of the project: the grid sits there
  const toggleMeasure = useRef<() => void>(() => {});
  const [measuring, setMeasuring] = useState(false);
  const [result, setResult] = useState<{ m: Measurement; a: SnapKind; b: SnapKind } | null>(null);

  const [manifest, setManifest] = useState<Manifest | null>(null);
  const [check, setCheck] = useState<CheckState>(); // the drawing check of the whole project; apart from the manifest, so an answer never reloads the models
  const [soloCheck, setSoloCheck] = useState<CheckState>(); // the same for a standalone model
  const [generationId, setGenerationId] = useState<string | null>(null); // a standalone model (?generation=)
  const [materials, setMaterials] = useState<MaterialMap>({}); // "<floor>/<element>" -> library id
  const materialsRef = useRef<MaterialMap>({});
  const applyMats = useRef<(m: MaterialMap) => void>(() => {});
  const [quality, setQuality] = useState<QualityId>(DEFAULT_QUALITY);
  useEffect(() => queueMicrotask(() => setQuality(startQuality(window.matchMedia("(pointer: coarse)").matches, window.devicePixelRatio))), []);
  const [site, setSiteState] = useState<SiteLighting>(NO_LIGHTING); // edited copy; `savedSite` is what the project holds
  const [savedSite, setSavedState] = useState<SiteLighting>(NO_LIGHTING);
  const [nowMs, setNowMs] = useState(() => Date.now()); // the sun follows the clock (refreshed every minute)
  const [droppedLights, setDroppedLights] = useState(0);
  const [selLight, setSelLight] = useState<string | null>(null);
  const lightState = useRef({ site, nowMs, quality, selLight });
  const manifestRef = useRef<Manifest | null>(null);
  useEffect(() => {
    manifestRef.current = manifest;
  }, [manifest]);
  const applyLighting = useRef<() => void>(() => {});
  const [shareToken, setShareToken] = useState<string | null>(null); // the read-only link token, for render-time reads
  const [renderOpen, setRenderOpen] = useState(false);
  const [renderState, setRenderState] = useState<RenderState>(IDLE_RENDER);
  const [traceSettings, setTraceSettings] = useState<TraceSettings>(DEFAULT_TRACE);
  const renderApi = useRef<{ start: (s: TraceSettings) => void; stop: () => void; shot: (r: ResolutionId) => void; reset: () => void }>({ start() {}, stop() {}, shot() {}, reset() {} });
  const siteRef = useRef(site);
  const savedSiteRef = useRef(savedSite);
  // the refs change together with the state, so a poll callback never reads a stale copy
  const setSite = useCallback((s: SiteLighting) => {
    siteRef.current = s;
    setSiteState(s);
  }, []);
  const setSavedSite = useCallback((s: SiteLighting) => {
    savedSiteRef.current = s;
    setSavedState(s);
  }, []);
  const [picked, setPicked] = useState<{ floor: string | null; id: string; type: string } | null>(null);
  const [viewing, setViewing] = useState<number | null>(null); // past version number, read-only
  // what to load: every floor's GLB of a project (id = floor id), or one model (id null)
  const [target, setTarget] = useState<{ stem: string; loads: { id: string | null; url: string }[] } | null>(null);
  const [building, setBuilding] = useState<Building | null>(null); // floors with offsets and stair pairings
  const [view, setView] = useState<View>({ mode: "whole", activeId: null, gap: GAP.default, ghost: false });
  const viewRef = useRef(view);
  const buildingRef = useRef<Building | null>(null);
  const applyView = useRef<(v: View, reframe: boolean, keepSelection?: boolean) => void>(() => {});
  const floorId = view.activeId;
  const share = useRef<string | null>(null); // read-only link token
  const syncSeq = useRef(0); // latest background manifest refresh; older answers are dropped
  const [sheetOpen, setSheetOpen] = useState(false); // the standalone model sheet: closed until something is selected or Info asks for it
  const [lightingOpen, setLightingOpen] = useState(false);
  const [shared, setShared] = useState<boolean | null>(null); // null until the URL is read; true: opened through a share link (no account pages)
  const projectTarget = (m: Manifest) => ({
    stem: m.name,
    loads: sortFloors(m.floors).map((f) => ({ id: f.id, url: glbUrl(f.generation_id, share.current) })),
  });

  // Resolve what to load from the query string. The scene effect below reloads on `target`.
  useEffect(() => {
    const query = { get: (k: keyof ModelViewerParams) => paramsRef.current[k] };
    share.current = query.get("share");
    queueMicrotask(() => setShareToken(share.current));
    queueMicrotask(() => setShared(share.current !== null));
    // ?project=<id>[&floor=<id>] loads a project floor; ?generation=<id> one API model;
    // ?model=<stem> a local /models file
    const project = query.get("project");
    const generation = query.get("generation");
    if (project !== null) {
      if (!isGenerationId(project)) return queueMicrotask(() => { setMissing(true); setStatus("error: invalid project id"); });
      const vq = query.get("version"); // read-only history view of an older version
      const version = vq === null ? undefined : Number(vq);
      if (version !== undefined && !(Number.isInteger(version) && version >= 1)) return queueMicrotask(() => setStatus("error: invalid version"));
      // a past version has no building data (it describes the current state): its floors keep their stored offsets
      Promise.all([getProject(project, fetch, version, share.current), version === undefined ? getBuilding(project, fetch, share.current) : null]).then(([r, br]) => {
        const m = r.ok ? parseManifest(r.manifest) : null;
        if (!r.ok && r.kind === "not_found") setMissing(true);
        if (!r.ok || !m) return setStatus(r.ok ? "error: malformed project manifest" : `error: ${r.message}`);
        // no building data (API error): the floors still show, without offsets and pairings
        if (br && !br.ok) queueMicrotask(() => setHint("Building data unavailable: floors are shown without offsets or pairings."));
        setViewing(version ?? null);
        const f = pickFloor(m, query.get("floor"));
        if (!f) return setStatus("error: project has no floors yet");
        lowestMm.current = Math.min(...m.floors.map((x) => x.elevation.value));
        setManifest(m);
        setCheck(m.check);
        setMaterials(m.materials ?? {});
        choices.reset(m.furnish_as ?? {});
        m.floors.forEach((f) => editsFor(f.id).reset(m.furniture?.[f.id] ?? []));
        views.reset(m.id, m.viewpoints ?? []);
        setSite(m.lighting ?? NO_LIGHTING);
        setSavedSite(m.lighting ?? NO_LIGHTING);
        setDroppedLights(m.lightingDropped ?? 0);
        setBuilding(br?.ok ? br.building : manifestBuilding(m));
        // ?floor= keeps showing just that floor (as before); without it the whole building
        setView({ mode: query.get("floor") ? "isolate" : "whole", activeId: f.id, gap: GAP.default, ghost: false });
        setTarget(projectTarget(m));
      }).catch(() => setStatus("error: could not load the project"));
    } else if (generation !== null) {
      if (!isGenerationId(generation)) return queueMicrotask(() => { setMissing(true); setStatus("error: invalid generation id"); });
      queueMicrotask(() => setGenerationId(generation));
      queueMicrotask(() => setTarget({ stem: `generation ${generation.slice(0, 8)}`, loads: [{ id: null, url: glbUrl(generation) }] }));
    } else {
      const name = resolveStem(query.get("model"));
      if (name === null) return queueMicrotask(() => setStatus("error: invalid model name (allowed: letters, digits, _ and -)"));
      queueMicrotask(() => setTarget({ stem: name, loads: [{ id: null, url: `/models/${name}.glb` }] }));
    }
  }, [setSite, setSavedSite, choices, editsFor, views, retry]);

  // Rooms live in the canonical JSON, not the GLB: list them for the loaded model (API models only).
  const roomsUrl = (target?.loads.find((l) => l.id === floorId) ?? target?.loads[0])?.url;
  useEffect(() => {
    if (!roomsUrl || !roomsUrl.includes("/artifacts/glb")) return queueMicrotask(() => setRooms([]));
    let live = true;
    fetchCanonical(canonicalUrl(roomsUrl))
      .then((c) => {
        if (!live) return;
        setRooms(c?.buildings?.[0]?.floors?.[0]?.rooms ?? []);
        setSoloCheck(canonicalCheck(c));
      })
      .catch(() => live && setRooms([]));
    return () => {
      live = false;
    };
  }, [roomsUrl]);

  // the scene reads the current view and building through refs; changing either re-places the floors
  useEffect(() => {
    materialsRef.current = materials;
    lightState.current.quality = quality; // applyMats reads it, and the effect that stores the rest runs after this one
    applyMats.current(QUALITY[quality].textures ? materials : {}); // accuracy: no textures, plain palette
  }, [materials, quality]);

  useEffect(() => {
    const t = setInterval(() => setNowMs(Date.now()), 60_000);
    return () => clearInterval(t);
  }, []);

  useEffect(() => {
    lightState.current = { site, nowMs, quality, selLight };
    siteRef.current = site;
    savedSiteRef.current = savedSite;
    applyLighting.current();
  }, [site, nowMs, quality, selLight, savedSite]);

  useEffect(() => {
    viewRef.current = view;
    buildingRef.current = building;
    applyView.current(view, false);
  }, [view, building]);

  useEffect(() => {
    if (!target) return;
    const { loads, stem } = target;
    const el = mount.current!;
    const scene = new THREE.Scene();
    const persp = new THREE.PerspectiveCamera(50, el.clientWidth / el.clientHeight, 0.1, 500);
    persp.position.set(10, 8, 10);
    const ortho = new THREE.OrthographicCamera(-1, 1, 1, -1, 0.1, 100);
    for (const c of [persp, ortho]) c.layers.enable(OUTLINE_LAYER);
    let camera: THREE.PerspectiveCamera | THREE.OrthographicCamera = persp;
    let planBox: THREE.Box3 | null = null;
    let saved3d: { position: THREE.Vector3; target: THREE.Vector3 } | null = null;
    // transparent: the stage gradient and grid behind the canvas are CSS (viewer.css)
    let renderer: THREE.WebGLRenderer;
    try {
      renderer = new THREE.WebGLRenderer({ antialias: true, alpha: true, powerPreference: "high-performance" });
    } catch {
      queueMicrotask(() => setNoGl(true));
      return;
    }
    renderer.setClearAlpha(0);
    renderer.localClippingEnabled = true; // the cutaway clips per material
    // a still model drops to ~10 fps after 2 s without input; any input, animation, walk or render returns to full rate
    let lastInput = performance.now();
    const wake = () => (lastInput = performance.now());
    // a lost context (phone app switch, too many contexts) is rebuilt once the page and tab are visible again
    const rebuild = () => {
      if (!lost.current || document.visibilityState !== "visible" || !activeRef.current) return;
      lost.current = false;
      const now = Date.now();
      rebuilds.current = rebuilds.current.filter((x) => now - x < 30_000).concat(now);
      if (rebuilds.current.length > 3) return (setGpuReset(true), setNoGl(true)); // a context that keeps dying: "Try again" is the user's call
      setAttempt((a) => a + 1);
    };
    const onLost = (e: Event) => {
      e.preventDefault();
      lost.current = true;
      rebuild();
    };
    document.addEventListener("visibilitychange", rebuild);
    onActive.current = rebuild;
    renderer.domElement.addEventListener("webglcontextlost", onLost);
    let accent = themeColor("accent", "#a3442a");
    renderer.setSize(el.clientWidth, el.clientHeight);
    el.appendChild(renderer.domElement);
    glCanvas.current = renderer.domElement;
    const controls = new OrbitControls(persp as THREE.Camera, renderer.domElement);
    controls.enableDamping = true;
    controls.dampingFactor = 0.08;

    // the lights are data (lib/lighting.ts); walk mode adds a fill so the roof underside and ceilings show
    const rig = createRig(scene, renderer); // sky, sun + shadows, reflections, ambient occlusion, user lights
    rig.resize(el.clientWidth, el.clientHeight);
    const fill = new THREE.HemisphereLight(WALK_FILL.sky, WALK_FILL.ground, WALK_FILL.intensity);
    const lamp = new THREE.PointLight(0xffe9cc, 0, 9, 1); // walking: the light of the room you stand in; linear falloff stands in for the bounce of the walls
    let lamplit: number | null = null; // 0..1: how far it is on; null before the first step of a walk
    /** Walking: the lamp glides to the room's ceiling lights, and takes over from the flat fill as it comes on. */
    const lightRoom = (dt: number) => {
      const pose = walker.pose;
      if (!pose) return void (lamplit = null);
      let to: THREE.Vector3 | null = null, above = 4; // the nearest ceiling overhead, not the one of the storey above it
      for (const [root, overhead] of ceilings) {
        if (!root.visible || !overhead.visible) continue;
        const eye = root.worldToLocal(pose.eye.clone()), at = lampAt(overhead, eye.x, eye.z);
        if (!at || at[1] + LAMP_DROP <= eye.y || at[1] - eye.y >= above) continue;
        above = at[1] - eye.y;
        to = root.localToWorld(new THREE.Vector3(...at));
      }
      const on = to ? 1 : 0, ease = Math.min(1, dt * 4);
      if (to) lamp.position.lerp(to, !lamplit || lamplit < 0.02 ? 1 : ease);
      lamplit = lamplit === null ? on : lamplit + (on - lamplit) * ease;
      lamp.intensity = LAMP * lamplit;
      fill.intensity = WALK_FILL.intensity * (1 - 0.6 * lamplit);
    };
    let grid = new THREE.GridHelper(20, 20); // 1 cell = 1 m; resized to the model once loaded
    scene.add(grid);
    // the grid follows the theme (the stage behind the canvas is CSS)
    const regrid = () => {
      wake();
      (grid.material as THREE.LineBasicMaterial).color.set(themeColor("ink-2", "#55575c"));
      accent = themeColor("accent", "#a3442a");
      around.theme();
      for (const o of mObjs) ((o as THREE.Mesh | THREE.Line).material as THREE.MeshBasicMaterial).color.set(o instanceof THREE.Line ? themeColor("ink", "#191a1c") : accent); // measure markers and line
      if (selected) (selected.mesh.material as THREE.MeshStandardMaterial).emissive.set(accent); // the picked element's highlight
      if (overlay) (overlay.material as THREE.MeshBasicMaterial).color.set(accent); // the picked opening's box
    };
    document.addEventListener("theme", regrid);
    // catches the building's shadow so it sits on the drafting paper
    const ground = new THREE.Mesh(new THREE.PlaneGeometry(1, 1), new THREE.ShadowMaterial({ opacity: 0.3 }));
    ground.rotation.x = -Math.PI / 2;
    ground.receiveShadow = true;
    scene.add(ground);
    const around = createSurroundings(scene); // nothing is built until the switch is on
    around.set(surroundRef.current && QUALITY[lightState.current.quality].textures);

    // --- selection: click (not drag) picks a mesh; a hit inside a wall's aperture picks the opening
    let model: THREE.Object3D | null = null;
    let disposed = false;
    const roots = new Map<string | null, THREE.Object3D>(); // one model per floor, placed by applyView
    // floors that can be picked or measured: drawn at full strength
    const pickable = () => [...roots.values()].filter((r) => r.visible && !r.userData.ghost);
    const rootOf = (o: THREE.Object3D) => {
      for (let p: THREE.Object3D | null = o; p; p = p.parent) if (p.userData?.floorRoot) return p;
      return null;
    };
    const doors: Door[] = [];
    let hintTimer: ReturnType<typeof setTimeout> | undefined;
    const notify = (msg: string) => {
      setHint(msg);
      clearTimeout(hintTimer);
      hintTimer = setTimeout(() => setHint(null), 4000);
    };
    let selected: { mesh: THREE.Mesh; original: THREE.Material | THREE.Material[] } | null = null;
    let overlay: THREE.Mesh | null = null;
    const cache = textureCache();
    let stagedShown = true; // the Furniture toggle: it also switches the staged finishes
    const staging = new Set<THREE.Object3D>(); // staged furniture groups, freed with the model
    const planned = planRooms.current; // each floor's rooms, for the furniture editor
    const finishes = new Map<THREE.Object3D, THREE.Group>(); // per floor: staged room-floor decals
    const trims = new Map<THREE.Object3D, THREE.Group>(); // per floor: staged skirting and casings
    const dressers = new Map<THREE.Object3D, () => number>(); // per floor: (re)build its style-dependent staging
    const ceilings = new Map<THREE.Object3D, THREE.Group>(); // per floor: staged cornice, recessed lights, fans
    const roofDecor = new Map<THREE.Object3D, THREE.Group>(); // per floor: rainwater pipes, water tank
    let ceilingShown = true; // the Ceiling toggle (drawn only while walking)
    // --- baked light (lib/bake.ts): shown in the open-top view and while walking, live light everywhere else
    const view3d = { roof: true, rendering: false };
    const unstaged = new Set<string | null>(loads.map((l) => l.id)); // floors whose staging is not settled yet
    const generationOf = (id: string | null) => loads.find((l) => l.id === id)?.url.match(/generations\/([0-9a-f]{32})\/artifacts\/glb/)?.[1];
    const bk = createBaker({
      floors: () => {
        if (!roots.size || unstaged.size) return null;
        const all = [...roots].map(([id, root]) => ({ root, generation: generationOf(id)! }));
        return all.every((f) => f.generation) ? all : null;
      },
      doorPivots: () => new Set(doors.map((d) => d.pivot)),
      allowed: () => !view3d.rendering && !measureOn && !(view3d.roof && [...roots.values()].some(hasRoof)) && QUALITY[lightState.current.quality].textures,
      around: (swap) => {
        wake(); // a finished bake changes what is drawn
        const keep = selected?.mesh;
        if (keep) clearSelection();
        swap();
        if (keep) highlight(keep);
        applyLighting.current();
        roots.forEach((r) => setGhost(r, !!r.userData.ghost));
        cutApply();
      },
      found: () => {
        setRoofOn(false);
        setRoof.current(false);
      },
      state: setBake,
      share: share.current,
    });
    baker.current = bk;
    const highlight = (mesh: THREE.Mesh) => {
      selected = { mesh, original: mesh.material };
      mesh.material = highlightCopy(mesh.material, accent);
    };
    applyMats.current = (map) => {
      wake();
      const keep = selected?.mesh; // the highlight sits on a clone of the old material: redo it
      if (keep) clearSelection();
      bk.stale(); // the live materials are about to change
      around.style(styleRef.current);
      // staged finishes (walls plaster, room floors by name) only where the user chose nothing; never saved
      const stagedLooks = stagedShown && QUALITY[lightState.current.quality].textures; // Accuracy shows nothing staged
      staging.forEach((g) => (g.visible = stagedLooks));
      const useDefaults = stagedLooks; // the building is finished even when no room could be furnished
      roots.forEach((r, id) => {
        const fid = id ?? "unsaved"; // a standalone model has no floor id: it still shows the defaults, it cannot hold choices
        applyMaterials(r, fid, useDefaults ? defaultMaterials(r, fid, map, styleRef.current) : map, cache);
        paintStaged(r, fid, map, useDefaults ? styleRef.current : null);
        // the roof and front are finished even when no room could be furnished
        paintRoof(r, stagedLooks ? styleRef.current : null, cache.get);
        paintFacade(r, stagedLooks ? styleRef.current : null, cache.get);
        setDoorLook(r, stagedLooks);
        setFacadeVisible(r, facadeRef.current);
        setCeilingVisible(r, ceilingShown); // a swapped ceiling material needs the depth offset again
        const fin = finishes.get(r);
        if (fin) fin.visible = useDefaults && !userChoseFloor(r, fid, map);
        const trim = trims.get(r);
        if (trim) trim.visible = useDefaults;
        const carried = roofDecor.get(r);
        if (carried) carried.visible = useDefaults;
        const overhead = ceilings.get(r);
        if (overhead) overhead.visible = useDefaults && ceilingShown;
      });
      if (keep) highlight(keep);
      applyView.current(viewRef.current, false, true); // new materials need the ghost state; the selection stays (a quality step-down lands here too)
      bk.changed();
    };
    const clearSelection = () => {
      if (selected) {
        disposeCopy(selected.mesh.material); // the highlight copy; the original goes back
        selected.mesh.material = selected.original;
      }
      if (overlay) {
        scene.remove(overlay);
        overlay.geometry.dispose();
        (overlay.material as THREE.Material).dispose();
      }
      selected = null;
      overlay = null;
    };
    const showOpening = (o: OpeningData, thicknessMm: number, baseY: number, shift: THREE.Vector2) => {
      overlay = new THREE.Mesh(
        new THREE.BoxGeometry(1, 1, 1),
        new THREE.MeshBasicMaterial({ color: accent, transparent: true, opacity: 0.45 }),
      );
      const { box, yaw } = openingFrame(o, thicknessMm, baseY, shift);
      box.getCenter(overlay.position);
      box.getSize(overlay.scale);
      overlay.rotation.y = yaw;
      scene.add(overlay);
    };
    const raycaster = new THREE.Raycaster();
    let down: { x: number; y: number } | null = null;
    const canvas = renderer.domElement;
    // --- measure mode: click A, click B (snapped to vertex/edge), third click restarts
    let measureOn = false;
    let pts: { p: THREE.Vector3; snap: SnapKind }[] = [];
    let mObjs: THREE.Object3D[] = [];
    const clearMeasure = () => {
      mObjs.forEach((o) => {
        scene.remove(o);
        (o as THREE.Mesh).geometry.dispose();
        ((o as THREE.Mesh).material as THREE.Material).dispose();
      });
      mObjs = [];
      pts = [];
      setResult(null);
    };
    const setMeasure = (on: boolean) => {
      if (on && walker.pos) return;
      measureOn = on;
      bk.sync(); // measuring always reads the exact, unbaked geometry
      if (on) {
        clearSelection();
        setPanel(null);
        pieceEditor.current?.select("", null);
        setRoomCtx(null);
      } else clearMeasure();
      setMeasuring(on);
    };
    toggleMeasure.current = () => setMeasure(!measureOn);
    const measureClick = (mesh: THREE.Mesh, hit: THREE.Vector3) => {
      if (pts.length === 2) clearMeasure();
      const s = snapPoint(hit, mesh, camera, { width: canvas.clientWidth, height: canvas.clientHeight }, 12);
      pts.push({ p: s.point, snap: s.snap });
      const mk = new THREE.Mesh(new THREE.SphereGeometry(0.05), new THREE.MeshBasicMaterial({ color: accent, depthTest: false }));
      mk.position.copy(s.point);
      mk.renderOrder = 1;
      scene.add(mk);
      mObjs.push(mk);
      if (pts.length < 2) return;
      const ln = new THREE.Line(
        new THREE.BufferGeometry().setFromPoints([pts[0].p, pts[1].p]),
        new THREE.LineBasicMaterial({ color: themeColor("ink", "#191a1c"), depthTest: false }),
      );
      ln.renderOrder = 1;
      scene.add(ln);
      mObjs.push(ln);
      setResult({ m: measure(pts[0].p, pts[1].p), a: pts[0].snap, b: pts[1].snap });
    };
    const onDown = (e: PointerEvent) => (down = { x: e.clientX, y: e.clientY });
    const rayAt = (x: number, y: number) => {
      const r = canvas.getBoundingClientRect();
      raycaster.setFromCamera(new THREE.Vector2(((x - r.left) / r.width) * 2 - 1, -((y - r.top) / r.height) * 2 + 1), camera);
      return raycaster.ray.clone();
    };
    // a door or window under a double click/tap: toggle a door (orbit and walk); say why when it cannot
    const toggleOpening = (o: OpeningData, pool: Door[]) => {
      const why = whyNoToggle(o, pool);
      if (why) return notify(why);
      const d = doorFor(pool, o.id);
      if (!d) return;
      const pos = walker.pos;
      if (pos && distanceToOpening(d, pos) > DOOR.reach) return notify("Too far from the door: walk closer.");
      if (pos && d.open && !canClose(d, pos)) return notify("Step out of the doorway first.");
      toggleDoor(d);
    };
    // A single click selects after a short wait (cancelled by a second click); a double click on a door
    // only toggles it: it neither selects nor opens the properties. Measuring needs no wait.
    const gate = createTapGate();
    const select = (ray: THREE.Ray) => {
      if (!model || walker.pos) return;
      const pick = pickElement(pickable(), ray, { facade: true });
      clearSelection();
      // a tap on a floor names its room for the furniture bar (Add, Reset room)
      const tapped = pick && rootOf(pick.mesh);
      const tappedId = tapped && (tapped.userData.floorId as string | null | undefined);
      if (allowEdit.current && pick && tapped && tappedId && (pick.mesh.userData.type === "floor_boundary" || pick.mesh.userData.type === "slab")) {
        const local = tapped.worldToLocal(pick.point.clone());
        const room = planned.get(tappedId)?.find((r) => inRoom(r, [local.x * 1000, -local.z * 1000]));
        setRoomCtx(room ? { floor: tappedId, room } : null);
      } else setRoomCtx(null);
      if (!pick) return setPanel(null);
      const ud = pick.mesh.userData as ElementData;
      setPanelFloor((rootOf(pick.mesh)?.userData.floorId as string | null) ?? null);
      if (pick.opening) {
        // opening selected: overlay only, so the host wall is not shown as selected too
        showOpening(pick.opening, ud.thickness?.value ?? 0, pick.baseY, pick.shift);
        return setPanel(describeOpening(pick.opening));
      }
      highlight(pick.mesh);
      setPicked({ floor: (rootOf(pick.mesh)?.userData.floorId as string | null) ?? null, id: ud.id, type: ud.type });
      setPanel(describeElement(ud, ud.type === "facade_part" ? facadeSize(pick.mesh) : undefined, buildingRef.current?.floors.find((f) => f.id === rootOf(pick.mesh)?.userData.floorId)?.name));
    };
    const onUp = (e: PointerEvent) => {
      // walking has its own taps (onLookUp); the piece editor owns the gesture that edited a piece
      if (pieceEditor.current?.consumed()) return;
      if (!down || !model || walker.pos || Math.hypot(e.clientX - down.x, e.clientY - down.y) > 4) return;
      const ray = rayAt(e.clientX, e.clientY);
      if (measureOn) {
        const pick = pickElement(pickable(), ray);
        return pick && measureClick(pick.mesh, pick.point);
      }
      gate.tap(
        { t: performance.now(), x: e.clientX, y: e.clientY },
        () => select(ray),
        () => {
          const hit = model && pickElement(pickable(), ray);
          if (hit?.opening) toggleOpening(hit.opening, doors.filter((d) => d.root === rootOf(hit.mesh)));
          else select(ray); // a double click elsewhere behaves like a click
        },
      );
    };
    canvas.addEventListener("pointerdown", onDown);
    canvas.addEventListener("pointerup", onUp);
    pieceEditor.current = createPieceEditor({
      canvas,
      camera: () => camera,
      controls,
      groups: () => staging,
      enabled: () => allowEdit.current && !walker.pos && !measureOn,
      walking: () => !!walker.pos,
      room: (floor, id) => planned.get(floor)?.find((r) => r.id === id),
      floor: (floor) => floorData.get(floor),
      occluders: pickable,
      accent: () => accent,
      onSelect: (sel) => {
        setSelPiece(sel);
        if (sel) {
          setRoomCtx(null);
          clearSelection();
          setPanel(null);
        }
      },
      onMove: (sel, x, y, rot) => moveSelected.current(sel, x, y, rot),
    });

    // --- walk mode (T23): WASD/arrows move, drag looks around, Esc or the button exits
    const walker = createWalker({
      camera: persp, doors, building: () => buildingRef.current, view: () => viewRef.current, notify, extraColliders: around.colliders, furniture: () => staging,
      tour: (status) => setTour((t) => (t && status ? { ...t, status } : null)),
    });
    // one pointer owns looking; a second finger on the canvas is ignored (the stick has its own)
    const fov = persp.fov;
    const near = persp.near;
    const lens = () => {
      persp.fov = walker.pos ? walkFov(persp.aspect, WALK.fov) : fov;
      persp.near = walker.pos ? WALK.near : near;
      persp.updateProjectionMatrix();
    };
    let look: { id: number; x: number; y: number; x0: number; y0: number; t0: number; dragged: boolean } | null = null;
    let lastTap: Tap | null = null;
    const exitWalk = () => {
      if (!walker.pos) return;
      bk.off(); // the walk's double-sided walls come off the live materials, then the bake copies them again
      const saved = walker.exit()!;
      look = null; // a finger still down (or a lost release) must not own the next walk's look
      lens();
      applyLighting.current(); // drops the walk fill
      persp.layers.disable(CEILING_LAYER);
      persp.layers.enable(OUTLINE_LAYER);
      cutting.walk = false;
      cutApply();
      bk.sync();
      camera.position.copy(saved.position);
      controls.target.copy(saved.target);
      controls.enabled = true;
      controls.update();
      setWalking(false);
      setTour(null);
    };
    const enterWalk = () => {
      if (!model) return;
      if (camera === ortho) return setStatus("switch to Perspective to walk");
      if (viewRef.current.mode === "exploded") return notify("Walking needs the floors stacked: choose Whole building or Isolate floor.");
      const entered = walker.enter(roots, controls.target, () => {
        setMeasure(false);
        clearSelection();
        setPanel(null);
        // last, so the walk changes the live, uncut materials and a bake swapped in later copies them
        cutting.walk = true; // walking shows the walls at full height
        bk.off();
        cutApply();
      });
      if (!entered) return setStatus("walk mode needs a floor boundary in the model");
      lens();
      bk.sync();
      applyLighting.current(); // adds the walk fill, unless the light is baked
      persp.layers.enable(CEILING_LAYER); // ceilings are drawn only while walking
      persp.layers.disable(OUTLINE_LAYER);
      controls.enabled = false;
      setWalking(true);
    };
    toggleWalk.current = () => (walker.pos ? exitWalk() : enterWalk());
    // shortcut: the tour covers the active floor only, plan stair legs when a whole-building tour is wanted
    const floorData = new Map<string | null, TourFloor & FloorIn>(); // each floor's canonical, once loaded
    let touring: WorldTour | null = null;
    const jump = (stop: number) => {
      if (!touring) return;
      const { feet, yaw } = touring.stand(stop);
      walker.place(feet, yaw);
      setTour((t) => t && { ...t, at: stop });
    };
    tourApi.current = {
      start() {
        const id = viewRef.current.activeId;
        const data = floorData.get(id);
        const root = roots.get(id);
        if (!data || !root) return notify("The room data for this floor is not loaded, so there is no tour.");
        exitWalk(); // re-entering puts this floor's walls in play
        enterWalk();
        if (!walker.pos)
          return notify(
            camera === ortho ? "The tour needs walking: leave Top-down view first."
              : viewRef.current.mode === "exploded" ? "The tour needs the floors stacked: choose Whole building or Isolate floor."
                : "The tour cannot start: walking is not possible on this model.",
          );
        touring = worldTour(data, root, doors);
        if (!touring.stops.length) return notify("No room on this floor is wide enough to stand in.");
        const still = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
        setTour({ status: still ? "jumping" : "playing", stops: touring.stops.map((s) => s.name), unreachable: touring.unreachable.map((r) => r.name), at: 0 });
        if (still) jump(0);
        else walker.follow(touring.path, touring.y);
      },
      pause: () => walker.pause(),
      resume: () => walker.resume(),
      stop() {
        walker.stopTour();
        setTour(null);
      },
      jump,
    };
    goView.current = (v) => {
      const root = roots.get(v.floor_id);
      if (!root) return notify("That view's floor is not in this model.");
      exitWalk(); // re-entering puts that floor's walls in play
      if (viewRef.current.activeId !== v.floor_id) showFloor.current(v.floor_id);
      enterWalk();
      const eye = new THREE.Vector3(...v.pos).add(root.position);
      walker.place(eye.setY(eye.y - WALK.eye), v.yaw, v.pitch);
    };
    pose.current = () => {
      const at = walker.pose;
      const b = buildingRef.current;
      const id = (at && b ? floorAtHeight(b, viewRef.current, at.feetY) : null) ?? viewRef.current.activeId;
      const root = roots.get(id);
      if (!at || !id || !root) return null;
      return { floor_id: id, pos: at.eye.sub(root.position).toArray(), yaw: at.yaw, pitch: at.pitch };
    };
    releaseKeys.current = () => {
      walker.suspend(); // an unfocused split pane still renders, so a tour would play on unwatched
      look = null;
    };
    walkStick.current = (x, y) => walker.move(x, y);
    const onKey = (e: KeyboardEvent, down: boolean) => {
      if (down && !focusedRef.current) return;
      if (down && e.target instanceof Element && e.target.closest("input, select, textarea")) return; // typing is not walking
      if (e.key === "Escape" && down) return measureOn ? setMeasure(false) : exitWalk();
      const pos = walker.pos;
      if (down && pos && e.key.toLowerCase() === "e" && !e.repeat) {
        walker.stop();
        const here = walker.doorsHere();
        const d = nearestDoor(here, pos);
        if (!d) return notify("No door within reach.");
        return toggleOpening(d.opening, here);
      }
      if (down && !e.ctrlKey && !e.metaKey && !e.altKey) walker.keyDown(e.key.toLowerCase()); // Ctrl+R reloads, not turns
      else walker.keyUp(e.key.toLowerCase());
    };
    const onKeyDown = (e: KeyboardEvent) => onKey(e, true);
    const onKeyUp = (e: KeyboardEvent) => onKey(e, false);
    const onLookDown = (e: PointerEvent) => {
      if (!walker.pos || !focusedRef.current) return;
      walker.stop();
      if (look && look.id !== e.pointerId) return; // the same pointer again: its release was lost
      look = { id: e.pointerId, x: e.clientX, y: e.clientY, x0: e.clientX, y0: e.clientY, t0: e.timeStamp, dragged: false };
    };
    const onLookMove = (e: PointerEvent) => {
      if (!walker.pos || look?.id !== e.pointerId) return;
      walker.look(e.clientX - look.x, e.clientY - look.y);
      look.x = e.clientX;
      look.y = e.clientY;
      // a fingertip wobbles more than a mouse
      look.dragged ||= Math.hypot(e.clientX - look.x0, e.clientY - look.y0) > (e.pointerType === "mouse" ? 4 : 10);
    };
    // a tap (no drag, no long press) while walking acts on what is under it at once
    const onLookUp = (e: PointerEvent) => {
      if (look?.id !== e.pointerId) return;
      const { dragged, t0 } = look;
      look = null;
      if (e.type !== "pointerup" || e.button !== 0 || dragged || e.timeStamp - t0 > 500 || !walker.pos) return;
      const tap = { t: e.timeStamp, x: e.clientX, y: e.clientY };
      const again = isDoubleTap(lastTap, tap); // a double click on a door must not open and shut it
      lastTap = again ? null : tap;
      if (!again) walker.tap(rayAt(e.clientX, e.clientY), pickable(), toggleOpening);
    };
    const onBlur = () => releaseKeys.current(); // focus lost while input is held: no release arrives
    window.addEventListener("blur", onBlur);
    window.addEventListener("keydown", onKeyDown);
    window.addEventListener("keyup", onKeyUp);
    canvas.addEventListener("pointerdown", onLookDown);
    canvas.addEventListener("pointermove", onLookMove);
    window.addEventListener("pointerup", onLookUp);
    window.addEventListener("pointercancel", onLookUp);
    let lastFrame = performance.now();

    let center = new THREE.Vector3();
    let size = 10;
    const fitPlan = () => {
      if (!planBox) return;
      const f = planFrustum(planBox, el.clientWidth / el.clientHeight, 0.1);
      Object.assign(ortho, { left: f.left, right: f.right, top: f.top, bottom: f.bottom, near: f.near, far: f.far });
      ortho.zoom = 1;
      ortho.position.copy(f.position);
      ortho.up.set(0, 0, -1); // plan up = -Z (plan Y -> -Z)
      controls.target.set(f.position.x, planBox.min.y, f.position.z);
      ortho.updateProjectionMatrix();
    };
    const place = (isTop: boolean) => {
      if (isTop && camera === persp && planBox) {
        saved3d = { position: persp.position.clone(), target: controls.target.clone() };
        camera = ortho;
        controls.object = ortho;
        controls.enableRotate = false;
        controls.mouseButtons.LEFT = THREE.MOUSE.PAN; // click-drag moves across the plan
        controls.touches.ONE = THREE.TOUCH.PAN;
        fitPlan();
      } else if (!isTop && camera === ortho && saved3d) {
        camera = persp;
        controls.object = persp;
        controls.enableRotate = true;
        controls.mouseButtons.LEFT = THREE.MOUSE.ROTATE;
        controls.touches.ONE = THREE.TOUCH.ROTATE;
        persp.position.copy(saved3d.position);
        controls.target.copy(saved3d.target);
      } else if (!isTop) {
        const d = (size * 1.05) / Math.min(1, persp.aspect); // initial 3D framing: fills the pane, narrow ones included
        controls.target.copy(center);
        persp.position.set(center.x + d, center.y + d * 0.7, center.z + d);
      }
      controls.update();
    };
    setTop.current = place;
    // keyboard orbit when the stage has focus: arrows orbit, +/- zoom, Home resets (walk mode has its own keys)
    const onStageKey = (e: KeyboardEvent) => {
      if (walker.pos || e.altKey || e.ctrlKey || e.metaKey || camera !== persp) return;
      if (e.key === "Home") {
        const d = (size * 1.05) / Math.min(1, persp.aspect);
        controls.target.copy(center);
        persp.position.set(center.x + d, center.y + d * 0.7, center.z + d);
      } else {
        const next = orbitKey(persp.position.clone().sub(controls.target), e.key);
        if (!next) return;
        persp.position.copy(controls.target).add(next);
      }
      e.preventDefault();
      controls.update();
      wake();
    };
    el.addEventListener("keydown", onStageKey);

    // the surroundings follow the building's footprint; they replace the grid while on
    const siteSync = () => {
      grid.visible = !around.isOn();
      if (!around.isOn() || !planBox) return;
      const b = planBox;
      around.update({ foot: { x0: b.min.x, z0: b.min.z, x1: b.max.x, z1: b.max.z }, y: Math.min(groundLevel(model!, lowestMm.current), b.max.y), doors: exteriorDoors([...roots.values()], doors) });
    };
    setSurround.current = () => {
      const want = surroundRef.current && lightState.current.quality !== "accuracy"; // the flat measured look shows no surroundings
      if (want === around.isOn()) return;
      around.set(want);
      siteSync();
    };
    // every floor's model is loaded once; applyView places, shows and ghosts them without reloading
    const frame = (reframe: boolean) => {
      if (!model) return new THREE.Box3();
      const box = new THREE.Box3();
      roots.forEach((r) => r.visible && box.union(modelBox(r)));
      if (box.isEmpty()) box.copy(modelBox(model));
      const s = box.getSize(new THREE.Vector3());
      center = box.getCenter(new THREE.Vector3());
      size = Math.max(s.x, s.z);
      planBox = box;
      rig.fit(box);
      // grid extends well past the model (3x its larger side, min 20 m, even cell count)
      const cells = Math.max(20, Math.ceil((size * 3) / 2) * 2);
      scene.remove(grid);
      grid.dispose();
      const hair = themeColor("ink-2", "#55575c");
      grid = new THREE.GridHelper(cells, cells, hair, hair);
      Object.assign(grid.material as THREE.Material, { transparent: true, opacity: 0.08 });
      ground.position.set(center.x, box.min.y - 0.005, center.z);
      ground.scale.set(cells, cells, 1);
      // at the floor level (top of the slab), not the model's lowest point: the slab is below grade
      grid.position.set(center.x, Math.min(groundLevel(model, lowestMm.current), box.max.y) - 0.002, center.z);
      scene.add(grid);
      siteSync();
      Object.assign(controls, orbitLimits(box));
      if (camera === ortho) fitPlan();
      else if (reframe) place(false);
      return box;
    };
    // cutaway: one clip plane per floor root, at that floor's world height (floors move with the view)
    const cutting = { user: false, walk: false, auto: false, tops: new Map<THREE.Object3D, number>(), planes: new Map<THREE.Object3D, THREE.Plane>() };
    const cutApply = () => {
      const on = cutting.user && !cutting.walk;
      roots.forEach((r) => {
        let plane = cutting.planes.get(r);
        if (!plane) cutting.planes.set(r, (plane = cutPlane(0)));
        plane.constant = cutHeight(r.position.y, cutting.tops.get(r) ?? 0);
        applyCutaway(r, on ? plane : null, (cutting.tops.get(r) ?? 0) + CUT_M);
        setRoofVisible(r, view3d.roof && !on); // a roof over walls cut at 2.1 m would hover 0.6 m above them
        if (bk.on()) selfLight(r, true, bk.shownLight()); // glass and the lids made just now
      });
    };
    setCut.current = (on) => {
      cutting.user = on;
      cutApply();
      bk.sync(); // the roof comes or goes with the cut
    };
    applyView.current = (v, reframe, keepSelection = false) => {
      wake();
      if (!model) return;
      const b = buildingRef.current;
      const lift = b ? placements(b, v) : null;
      for (const [id, root] of roots) {
        const at = (id !== null && lift?.get(id)) || { x: 0, y: 0, z: 0 };
        root.position.set(at.x, at.y, at.z);
        const state = id !== null && b ? floorState(v, id) : "visible";
        root.visible = state !== "hidden";
        setGhost(root, state === "ghost");
      }
      model.updateMatrixWorld(true);
      cutApply();
      if (!keepSelection) {
        clearSelection();
        setPanel(null);
      }
      frame(reframe);
    };
    let lastSky = 1;
    applyLighting.current = () => {
      const { site: st, nowMs: now, quality: ql, selLight: sel } = lightState.current;
      const q = QUALITY[ql];
      let sunDir: [number, number, number] | null = null;
      let day = { sun: 1, sky: 1 };
      if (q.artificial && st.location) {
        const p = sunPosition(st.location.latitude, st.location.longitude, now);
        sunDir = sunDirection(p.azimuth, p.elevation, st.north_deg);
        day = daylight(p.elevation);
      }
      lastSky = day.sky;
      around.light(day.sky, bk.on(), ql);
      setSurround.current(true); // Accuracy hides the surroundings
      for (const l of [fill, lamp]) setWalkFill(scene, l, !!walker.pos && !bk.on()); // inside, down-facing surfaces get no sun or sky
      const wood = LIBRARY.find((d) => d.id === "wood-floor-oak"); // the same oak as the staged room floors, so door thresholds match
      roots.forEach((r) => {
        applyWarmPalette(r, q.textures, wood && cache.get(wood).map);
        setReliefVisible(r, q.textures && !bk.on());
      });
      rig.update(
        { quality: q, sunDir, sunStrength: day.sun, skyStrength: day.sky, lights: st.lights, selectedLight: sel, baked: bk.on() },
        { rootOf: (id) => roots.get(id), elevationMm: (id) => manifestRef.current?.floors.find((f) => f.id === id)?.elevation.value ?? 0 },
      );
    };
    // --- render panel: path-traced still and realtime screenshot of the current view
    let still: Still | null = null;
    const epoch = cancelToken(); // closing the panel cancels a start that is still building
    let resultUrl: string | null = null;
    const dropResult = () => {
      if (resultUrl) URL.revokeObjectURL(resultUrl);
      resultUrl = null;
    };
    const sized = (res: ResolutionId) => {
      const sz = outputSize(res, { w: el.clientWidth, h: el.clientHeight }, maxRenderDim(renderer));
      return { sz, note: sz.clamped ? `The requested resolution was reduced to ${sz.w} x ${sz.h} px, the largest this GPU allows.` : null };
    };
    const finishWith = (blob: Blob | null, sz: { w: number; h: number }, kind: "render" | "screenshot", note: string | null) => {
      dropResult();
      if (!blob) return setRenderState({ ...IDLE_RENDER, phase: "error", message: "The browser could not produce the PNG." });
      resultUrl = URL.createObjectURL(blob);
      setRenderState({ ...IDLE_RENDER, phase: "done", size: sz, message: note, result: { url: resultUrl, name: stillName(stem, sz.w, sz.h, kind), kind } });
    };
    renderApi.current = {
      reset: () => {
        epoch.cancel();
        still?.dispose(); // stops the sampling loop first
        still = null;
        view3d.rendering = false;
        bk.sync();
        dropResult();
        setRenderState(IDLE_RENDER);
      },
      stop: () => still?.stop(),
      shot: async (res) => {
        if (still) return;
        clearSelection();
        const { sz, note } = sized(res);
        try {
          const blob = await rig.capture(scene, camera, persp, sz.w, sz.h);
          finishWith(blob, sz, "screenshot", note);
        } catch (e) {
          setRenderState({ ...IDLE_RENDER, phase: "error", message: `Screenshot failed: ${e instanceof Error ? e.message : String(e)}` });
        }
      },
      start: async (raw) => {
        if (still) return;
        const mine = epoch.next();
        const cancelled = () => !epoch.isCurrent(mine);
        const settings = clampTrace(raw);
        view3d.rendering = true; // the path tracer lights the scene itself: it needs the live lights
        bk.sync();
        clearSelection();
        dropResult();
        const sized0 = sized(settings.resolution);
        const sz = sized0.sz;
        // the path tracer cannot clip: say so, the realtime screenshot does follow the Cutaway view
        const note = [sized0.note, cutting.user && !cutting.walk ? "Path tracing ignores Cutaway: this image shows the walls at full height. The realtime screenshot follows the Cutaway view." : null].filter(Boolean).join(" ") || null;
        setRenderState({ ...IDLE_RENDER, phase: "building", size: sz, message: note });
        try {
          const st = await beginStill({
            scene, camera, settings, size: sz, accuracy: lightState.current.quality === "accuracy", skyStrength: lastSky,
            // the tracer ignores layers: what this camera does not draw (ceilings in orbit) is hidden too, and so are
            // the cut lids, which sit inside the full-height walls
            hide: [grid, ground, rig.hemi, fill, ...scene.getObjectsByProperty("type", "LineSegments"), ...[...roots.values()].flatMap((r) => r.children.filter((c) => c.userData.decor)), ...scene.getObjectsByProperty("isMesh", true).filter((m) => m.userData.cap || !m.layers.test(camera.layers))],
            isCancelled: cancelled,
            isPaused: () => !activeRef.current,
            onStatus: (status) => setRenderState((r) => (r.phase === "building" || r.phase === "running" ? { ...r, phase: "running", status } : r)),
          });
          still = st;
          setRenderState((r) => ({ ...r, phase: "running", canvas: st.canvas }));
          await st.done;
          if (cancelled()) return; // closed meanwhile: reset() already disposed it
          const blob = await st.png();
          st.dispose();
          still = null;
          if (cancelled()) return;
          finishWith(blob, sz, "render", note);
        } catch (e) {
          if (e === CANCELLED || cancelled()) return; // closed while building: beginStill restored the scene
          still?.dispose();
          still = null;
          setRenderState({ ...IDLE_RENDER, phase: "error", size: sz, message: `Path tracing failed: ${e instanceof Error ? e.message : String(e)}` });
        }
      },
    };
    const applyAll = () => roots.forEach((r, id) => {
      applyMaterials(r, id, materialsRef.current, cache);
      setCeilingVisible(r, ceilingShown);
    });
    const loader = new GLTFLoader();
    loadFloors(
      loads.map((l) => l.url),
      (url, bytes) => loader.loadAsync(url, (e) => !disposed && e.lengthComputable && bytes(e.loaded, e.total)),
      (f) => !disposed && setProgress(f),
    )
      .then((results) => {
        setProgress(null);
        if (disposed) {
          results.forEach((r) => r.ok && disposeModel(r.value.scene)); // landed after unmount: free it
          return;
        }
        const failed = loads.filter((_, i) => !results[i].ok);
        if (failed.length === loads.length) throw new Error("no floor loaded"); // the catch below reports it
        failed.forEach((l) => unstaged.delete(l.id)); // nothing to stage on a floor that did not load
        if (failed.length) {
          const names = failed.map((l) => buildingRef.current?.floors.find((f) => f.id === l.id)?.name ?? "A floor");
          setHint(`${names.join(", ")} could not be loaded; the other floors are shown.`);
        }
        const group = new THREE.Group();
        scene.add(group);
        model = group;
        results.forEach((r, i) => {
          if (!r.ok) return;
          const root = r.value.scene;
          roots.set(loads[i].id, root);
          doors.push(...mountFloor(group, root, loads[i].id, rig.prepare));
        });
        addRelief([...roots.values()]); // after the doors are rigged, while the floors sit at the origin
        setRoofPresent([...roots.values()].some(hasRoof)); // only the top floor has one
        setRoofOn(true);
        setRoof.current = (on) => {
          view3d.roof = on;
          cutApply(); // shows the roof only when the walls are not cut
          bk.sync();
        };
        setFacadePresent([...roots.values()].some(hasFacade));
        setFacade.current = (on) => {
          facadeRef.current = on;
          roots.forEach((r) => setFacadeVisible(r, on));
          bk.sync(); // the bake key follows what is shown
        };
        setFacade.current(facadeRef.current);
        setCeilingPresent([...roots.values()].some(hasCeiling));
        setCeilingOn(true);
        setCeiling.current = (on) => {
          ceilingShown = on;
          roots.forEach((r) => setCeilingVisible(r, on));
          ceilings.forEach((c, r) => (c.visible = on && !!trims.get(r)?.visible)); // set together with the trim
        };
        // staged furniture: rule-based from each floor's canonical rooms and openings; the GLB is untouched
        const tops = new Map([...roots].map(([id, root]) => [id, floorTop(root)]));
        roots.forEach((r, id) => cutting.tops.set(r, tops.get(id) ?? 0));
        const refresh = () => applyMats.current(QUALITY[lightState.current.quality].textures ? materialsRef.current : {});
        setStagedVisible.current = (on) => {
          stagedShown = on;
          refresh();
        };
        restyle.current = () => {
          dressers.forEach((dress) => dress());
          refresh();
        };
        const counts = new Map<string | null, { pieces: number; skipped: number; limited: number; untrimmed: number; dropped: number; empty: EmptyRoom[] }>();
        const report = () => {
          const all = [...counts.values()];
          setStaged(all.reduce((n, c) => n + c.pieces, 0));
          setStagedSkipped(all.reduce((n, c) => n + c.skipped, 0));
          setStagedLimited(all.reduce((n, c) => n + c.limited, 0));
          setTrimSkipped(all.reduce((n, c) => n + c.untrimmed, 0));
          setDroppedEdits(all.reduce((n, c) => n + c.dropped, 0));
          setEmptyRooms(Object.fromEntries([...counts].map(([id, c]) => [id ?? "", c.empty])));
        };
        const stagers: (() => void)[] = [];
        restage.current = () => stagers.forEach((stage) => stage());
        const settled = (id: string | null) => {
          if (disposed) return;
          unstaged.delete(id);
          if (!unstaged.size) bk.changed();
        };
        // every GLB is one generation with one canonical floor; a canonical with several is not matched, so nothing is staged
        const canonical = new Map(
          loads.filter((l) => l.url.includes("/artifacts/glb")).map((l) => [
            l.id,
            fetchCanonical(canonicalUrl(l.url))
              .then((c) => {
                const floors = c?.buildings?.[0]?.floors;
                return floors?.length === 1 ? { ...floors[0], house_style: c.parameters?.house_style?.value } : null;
              }),
          ]),
        );
        // the whole building, lowest floor first: a rainwater pipe runs down past every floor under its roof
        const building: Promise<Level[]> = Promise.all(
          [...canonical].map(async ([id, own]): Promise<Level | null> => {
            const floor = await own.catch(() => null);
            const at = buildingRef.current?.floors.find((x) => x.id === id);
            return floor?.rooms ? { id, floor, offset: at?.offset ?? { x: 0, y: 0 }, elevation: at?.elevation ?? floor.elevation.value } : null;
          }),
        ).then((all) => all.filter((x): x is Level => !!x).sort((a, b) => a.elevation - b.elevation));
        loads.forEach((l) => {
          const root = roots.get(l.id);
          const own = canonical.get(l.id);
          if (!root || !own) return;
          // stairs of the floor below come up into this one. History views have offsets only, so the stairs come
          // from that floor's canonical, not from the building data.
          const levels = buildingRef.current?.floors ?? [];
          const here = levels.find((x) => x.id === l.id);
          const below = here && levels.filter((x) => x.elevation < here.elevation).at(-1);
          Promise.all([own, below && canonical.get(below.id), building])
            .then(([fl, low, storeys]) => {
              if (disposed) return;
              if (!fl?.rooms || (below && !low)) return settled(l.id); // stairwell unknown: nothing staged rather than furniture over it
              const stairs = below ? [...(fl.stairs ?? []), ...arriving(low.stairs ?? [], below.offset, here.offset)] : fl.stairs;
              floorData.set(l.id, { ...fl, stairs });
              planned.set(l.id, fl.rooms);
              dressDoors(root, fl);
              const y0 = tops.get(l.id) ?? 0;
              let drawn: string | null = null; // the choices this floor was last built with
              let round = 0;
              let group: THREE.Group | null = null;
              let builtAs = ""; // the room types the group and its finishes were built for
              let untrimmed = 0;
              const stage = () => {
                const floor = withChoices({ ...fl, stairs }, l.id ?? "", choicesRef.current);
                const ops = furnitureRef.current[l.id ?? ""] ?? [];
                const types = floor.rooms.map((r: RoomIn) => r.as ?? "").join();
                const sig = types + "|" + JSON.stringify(ops) + (loadedIndex() === undefined ? "" : "|c");
                if (sig === drawn) return;
                drawn = sig;
                const mine = ++round; // an older build's models landing late must not settle this one
                unstaged.add(l.id);
                bk.stale(); // the baked copies come off before their meshes are freed
                let kept = types === builtAs ? group : null; // edits only: the group is updated in place
                if (group && !kept) {
                  staging.delete(group);
                  disposeFurniture(group);
                  group = null;
                }
                builtAs = types;
                const upgraded = () => !disposed && mine === round && refresh();
                const f = kept ? updateFurniture(kept, floor, y0, upgraded, ops) : buildFurniture(floor, y0, upgraded, ops);
                if (kept && !f.count) {
                  staging.delete(kept);
                  disposeFurniture(kept);
                  kept = group = null;
                }
                // the staged ceiling makes room for the hanging lamps, so it follows every furniture edit
                const hang = () => {
                  const hung = ceilings.get(root), under = ceilingY(root);
                  if (hung) disposeFurniture(hung);
                  ceilings.delete(root);
                  if (under === null) return;
                  const overhead = buildCeiling(floor, under, STYLES[styleRef.current].ceiling, furnished(floor, ops).pieces);
                  overhead.visible = ceilingShown;
                  root.add(overhead);
                  ceilings.set(root, overhead);
                };
                const dress = () => {
                  const old = finishes.get(root);
                  if (old) disposeFurniture(old); // the textures stay in the shared cache
                  const fin = buildFloorFinishes(floor, y0, cache.get, styleRef.current);
                  root.add(fin.group);
                  finishes.set(root, fin.group);
                  const was = trims.get(root);
                  if (was) disposeFurniture(was);
                  const trim = buildTrim(floor, y0, STYLES[styleRef.current].trim);
                  root.add(trim.group);
                  trims.set(root, trim.group);
                  hang();
                  const bare = roofDecor.get(root), carried = buildRoofDecor(storeys, l.id, STYLES[styleRef.current].roof.roof_gutter ?? "#e9e1d4");
                  if (bare) disposeFurniture(bare);
                  roofDecor.delete(root);
                  if (carried) {
                    root.add(carried);
                    roofDecor.set(root, carried);
                  }
                  return trim.skipped;
                };
                dressers.set(root, dress);
                if (kept) hang(); // same rooms: the finishes and trim stand
                else untrimmed = dress();
                if (!kept && f.count) {
                  group = f.group;
                  group.userData.floorId = l.id;
                  root.add(group);
                  staging.add(group);
                  if (!cutting.auto && ![...roots.values()].some(hasRoof)) {
                    cutting.auto = true; // once per model: staged rooms without a roof read from above, so cut by default; a later Off sticks
                    cutting.user = true;
                    setCutOn(true);
                  }
                }
                const empty = [...f.skipped.map((x) => ({ room: x.room, name: x.name, type: null, fitted: false })), ...f.chosen];
                counts.set(l.id, { pieces: f.count, skipped: f.skipped.length, limited: f.limited, untrimmed, dropped: f.dropped.length, empty: empty.sort((x, y) => x.room.localeCompare(y.room)) });
                report();
                refresh(); // finishes, then ghosting reaches the new meshes
                pieceEditor.current?.reattach(); // the selected piece is a new object now
                if (selectAfter.current?.floor === l.id) {
                  pieceEditor.current?.select(selectAfter.current.floor, selectAfter.current.id);
                  selectAfter.current = null;
                }
                void f.ready.then(() => mine === round && settled(l.id));
              };
              stagers.push(stage);
              stage();
            })
            .catch(() => settled(l.id)); // no furniture is not an error: the model shows as before; the floor must not wait for it
        });
        applyAll();
        applyLighting.current();
        applyView.current(viewRef.current, false);
        const s = frame(true).getSize(new THREE.Vector3());
        // a standalone model has no name here: its stem is "generation <id>", which says nothing to a person
        setWalkable([...roots.values()].some((r) => spawnPoint(r) !== null));
        const line = `${stem.startsWith("generation ") ? "Unsaved model" : stem}: ${s.x.toFixed(2)} m x ${s.z.toFixed(2)} m, ${s.y.toFixed(2)} m tall`;
        setDims(line.slice(line.indexOf(": ") + 2)); // the name is on the page already
        setStatus(line);
      })
      .catch(() => {
        console.warn(`could not load ${loads.map((l) => l.url).join(", ")}: missing, unreachable or not a valid GLB (API models: is the backend running and on the same data dir? ?model=: copy it to apps/web/public/models/)`);
        setStatus("error: the file is missing or unreachable");
        setWalkable(false); // nothing to walk in: Walk must not stay in its loading state
      });

    // the selected room's name and area ride on its label point
    const pinAt = new THREE.Vector3();
    const placePin = () => {
      const el2 = pinEl.current;
      const at = pinRoom.current;
      const root = at && roots.get(at.floor);
      if (!el2) return;
      el2.hidden = !at || !root || !root.visible;
      if (el2.hidden || !at || !root) return;
      pinAt.set(at.x / 1000, (at.elevationMm + 1000) / 1000, -at.y / 1000).add(root.position).project(camera);
      el2.style.translate = `calc(${((pinAt.x + 1) / 2) * el.clientWidth}px - 50%) calc(${((1 - pinAt.y) / 2) * el.clientHeight}px - 50%)`;
    };
    const fps = createFpsMeter();
    const slowStart = createFrameBudget(); // a sustained slow start steps the preset down, once
    let drew = false; // the tick before this one drew a frame, so the gap is what that frame cost
    const wakeEvents = ["pointerdown", "pointermove", "wheel", "keydown"] as const;
    wakeEvents.forEach((n) => window.addEventListener(n, wake, { passive: true }));
    controls.addEventListener("change", wake);
    const loop = () => {
      const t = performance.now();
      const gap = t - lastFrame;
      const dt = Math.min(0.05, gap / 1000);
      if (!walker.pos) controls.update(); // settles the damping; a 'change' wakes the loop while it moves
      // on demand: a still scene draws nothing; lastFrame is kept, so the next drawn frame sees the whole gap
      if (!needsFrame({ now: t, lastInput, walking: !!walker.pos, rendering: view3d.rendering, doorsMoving: doors.some((d) => d.angle !== (d.open ? DOOR.open : 0)) })) {
        drew = false;
        return;
      }
      const rate = fps(t);
      if (rate !== null && fpsEl.current) fpsEl.current.textContent = `${rate} fps`;
      const steps = drew ? slowStart(gap) : 0;
      if (steps) queueMicrotask(() => !disposed && setQuality((q) => (steps > 1 ? stepDown(stepDown(q)) : stepDown(q))));
      drew = true;
      lastFrame = t;
      animateDoors(doors, dt);
      walker.step(dt);
      lightRoom(dt);
      rig.render(scene, camera, persp);
      placePin();
    };
    setLoop.current = (on) => {
      if (on) wake();
      if (on) lastFrame = performance.now(); // no huge door-animation step after a pause
      renderer.setAnimationLoop(on ? loop : null);
    };
    setLoop.current(activeRef.current);
    wakeRef.current = wake;
    const unwakeAssets = wakeOnAssets(THREE.DefaultLoadingManager, wake); // a texture or GLB part that lands while still must draw
    const onResize = () => {
      wake();
      persp.aspect = el.clientWidth / el.clientHeight;
      lens(); // also on rotating the phone mid-walk
      if (camera === ortho) fitPlan();
      rig.resize(el.clientWidth, el.clientHeight);
    };
    window.addEventListener("resize", onResize);
    // a tab that was hidden has no size until it is shown, and the sidebar can be resized: follow the container
    // debounced: dragging a splitter would otherwise reallocate the GL buffers every frame
    let roTimer: ReturnType<typeof setTimeout> | undefined;
    const ro = new ResizeObserver(() => {
      clearTimeout(roTimer);
      roTimer = setTimeout(() => el.clientWidth > 0 && el.clientHeight > 0 && onResize(), 120);
    });
    ro.observe(el);
    return () => {
      disposed = true;
      bk.dispose(); // first: the live materials go back on the meshes freed below
      baker.current = null;
      setBake(NO_BAKE);
      setStagedVisible.current = () => {};
      restage.current = () => {};
      pieceEditor.current?.dispose();
      pieceEditor.current = null;
      planned.clear();
      setSelPiece(null);
      setRoomCtx(null);
      setDroppedEdits(0);
      setEmptyRooms({});
      staging.forEach(disposeFurniture);
      staging.clear();
      finishes.forEach(disposeFurniture);
      finishes.clear();
      trims.forEach(disposeFurniture);
      trims.clear();
      ceilings.forEach(disposeFurniture);
      ceilings.clear();
      roofDecor.forEach(disposeFurniture);
      roofDecor.clear();
      dressers.clear();
      setTrimSkipped(0);
      restyle.current = () => {};
      setStaged(0);
      setStagedSkipped(0);
      setStagedLimited(0);
      setStagedOn(true);
      setCutOn(false);
      applyView.current = () => {};
      applyMats.current = () => {};
      setCut.current = () => {};
      setSurround.current = () => {};
      applyLighting.current = () => {};
      renderApi.current.reset();
      renderApi.current = { start() {}, stop() {}, shot() {}, reset() {} };
      ro.disconnect();
      clearTimeout(roTimer);
      wakeEvents.forEach((n) => window.removeEventListener(n, wake));
      controls.removeEventListener("change", wake);
      window.removeEventListener("resize", onResize);
      canvas.removeEventListener("pointerdown", onDown);
      canvas.removeEventListener("pointerup", onUp);
      window.removeEventListener("blur", onBlur);
      window.removeEventListener("keydown", onKeyDown);
      el.removeEventListener("keydown", onStageKey);
      unwakeAssets();
      window.removeEventListener("keyup", onKeyUp);
      canvas.removeEventListener("pointerdown", onLookDown);
      canvas.removeEventListener("pointermove", onLookMove);
      window.removeEventListener("pointerup", onLookUp);
      window.removeEventListener("pointercancel", onLookUp);
      exitWalk();
      gate.cancel(); // a pending single click must not run on a disposed scene
      clearTimeout(hintTimer);
      clearSelection();
      clearMeasure();
      if (model) disposeModel(model); // free the previous floor's GPU memory when switching
      cache.dispose();
      around.dispose();
      rig.dispose();
      setLoop.current = () => {};
      renderer.setAnimationLoop(null);
      controls.dispose();
      document.removeEventListener("theme", regrid);
      renderer.domElement.removeEventListener("webglcontextlost", onLost);
      document.removeEventListener("visibilitychange", rebuild);
      onActive.current = () => {};
      renderer.forceContextLoss(); // the browser caps live WebGL contexts: free this one now
      renderer.dispose();
      el.removeChild(renderer.domElement);
    };
  }, [target, setSite, attempt]);

  // The model of a project floor can be regenerated elsewhere (Parameters tab, another tab): when this
  // tab regains focus, reload the manifest and building, and reload the models if a floor changed.
  useEffect(() => {
    if (!manifest || viewing !== null) return;
    if (!active) {
      wasHidden.current = true; // a hidden tab does not sync; it does when shown again
      return;
    }
    // offsets count too: they move the stairwells that furniture keeps clear on the floor above
    const key = (m: Manifest) => sortFloors(m.floors).map((f) => `${f.id}:${f.generation_id}:${f.offset?.x ?? 0}:${f.offset?.y ?? 0}`).join();
    const onFocus = () => {
      const mine = ++syncSeq.current;
      return Promise.all([getProject(manifest.id, fetch, undefined, share.current), getBuilding(manifest.id, fetch, share.current)]).then(([r, br]) => {
        if (mine !== syncSeq.current) return; // a newer pass (or a changed manifest) owns the state
        const m = r.ok ? parseManifest(r.manifest) : null;
        if (!m || !br.ok || m.floors.length === 0) return;
        setBuilding((old) => (sameBuilding(old, br.building) ? old : br.building)); // only when offsets or pairings changed
        const lt = m.lighting ?? NO_LIGHTING;
        if (JSON.stringify(savedSiteRef.current) !== JSON.stringify(lt)) {
          if (JSON.stringify(siteRef.current) === JSON.stringify(savedSiteRef.current)) setSite(lt); // unsaved edits are kept
          setSavedSite(lt);
          setDroppedLights(m.lightingDropped ?? 0);
        }
        setMaterials((old) => (JSON.stringify(old) === JSON.stringify(m.materials ?? {}) ? old : (m.materials ?? {})));
        choices.reset(m.furnish_as ?? {});
        m.floors.forEach((f) => editsFor(f.id).reset(m.furniture?.[f.id] ?? []));
        views.reset(m.id, m.viewpoints ?? []);
        setCheck((old) => (JSON.stringify(old) === JSON.stringify(m.check) ? old : m.check));
        if (key(m) === key(manifest)) return;
        lowestMm.current = Math.min(...m.floors.map((x) => x.elevation.value));
        setManifest(m);
        setView((v) => (m.floors.some((f) => f.id === v.activeId) ? v : { ...v, activeId: pickFloor(m, null)!.id }));
        setTarget(projectTarget(m));
      });
    };
    let last = 0;
    const onVisible = () => document.visibilityState === "visible" && onFocus();
    const onWinFocus = () => {
      if (Date.now() - last < 1000) return; // focus and visibilitychange fire together; at most one pass a second
      last = Date.now();
      void onVisible();
    };
    if (wasHidden.current) {
      wasHidden.current = false;
      void onFocus();
    }
    const offChanged = onProjectsChanged(onFocus); // a plan saved in this window; unsaved lighting is kept (above)
    window.addEventListener("focus", onWinFocus);
    document.addEventListener("visibilitychange", onVisible); // coming back to this browser tab
    return () => {
      // eslint-disable-next-line react-hooks/exhaustive-deps -- a counter, not a DOM node
      syncSeq.current++; // a pass started for the old manifest must not write
      offChanged();
      window.removeEventListener("focus", onWinFocus);
      document.removeEventListener("visibilitychange", onVisible);
    };
  }, [manifest, viewing, active, setSite, setSavedSite, choices, editsFor, views]);

  const floors = manifest ? sortFloors(manifest.floors) : [];
  const current = floors.find((f) => f.id === floorId);
  // the floor switcher picks the active floor (the one isolated, spawned in, and described); no reload
  const selectFloor = (f: Floor) => {
    if (!manifest || f.id === floorId) return;
    tourApi.current.stop();
    setPanel(null);
    setView((v) => ({ ...v, activeId: f.id }));
    applyView.current({ ...viewRef.current, activeId: f.id }, true);
    if (viewRef.current.mode === "isolate" && !embeddedRef.current) window.history.replaceState(null, "", viewerUrl(manifest.id, f.id, viewing ?? undefined, share.current));
  };
  useEffect(() => {
    showFloor.current = (id) => {
      const f = floors.find((x) => x.id === id);
      if (!f) return;
      selectFloor(f);
      viewRef.current = { ...viewRef.current, activeId: id }; // walking starts before the next render
    };
  });
  const changeView = (v: View, reframe: boolean) => {
    tourApi.current.stop();
    setView(v);
    applyView.current(v, reframe);
    if (manifest && v.activeId && v.mode === "isolate" && !embeddedRef.current) window.history.replaceState(null, "", viewerUrl(manifest.id, v.activeId, viewing ?? undefined, share.current));
  };
  const activeFloor = building?.floors.find((f) => f.id === floorId);
  const canEdit = !!manifest && viewing === null && shared === false && (manifest.role === "owner" || manifest.role === "editor");
  const siteDirty = JSON.stringify(site) !== JSON.stringify(savedSite);
  const saveSite = async () => {
    if (!manifest) return;
    const r = await putLighting(manifest.id, site);
    if (r.ok) {
      setSavedSite(r.lighting);
      setDroppedLights(0); // the server now holds what is shown
    }
    else setHint(`Could not save lighting: ${r.message}`);
  };
  const sunPos = site.location && QUALITY[quality].artificial ? sunPosition(site.location.latitude, site.location.longitude, nowMs) : null;
  const changeMaterial = async (key: string, lib: string | null) => {
    if (!manifest) return;
    const old = materials;
    const next = { ...old };
    if (lib) next[key] = lib;
    else delete next[key];
    setMaterials(next);
    const r = await putMaterials(manifest.id, next);
    if (!r.ok) {
      setMaterials(old);
      setHint(`Could not save material: ${r.message}`);
    }
  };

  const chooseRoom = (roomId: string, type: RoomType | null) => {
    if (!manifest || !current) return;
    const { id: pid } = manifest;
    const { id: fid, generation_id: gen } = current;
    setHint(null);
    void choices.set(`${fid}/${roomId}`, type, () => putFurnishAs(pid, fid, roomId, type, gen));
  };

  // ---- furniture edits (the shown floor's ops; one change = one op, saved in order)
  const barFloor = selPiece ? selPiece.floor : roomCtx?.floor ?? null;
  const barRoom = selPiece ? selPiece.room : roomCtx?.room;
  const saveOps = (fid: string, next: (ops: FurnitureOp[]) => FurnitureOp[]) => {
    const fl = manifest?.floors.find((f) => f.id === fid);
    if (!manifest || !fl || !canEdit) return;
    setHint(null);
    const e = editsFor(fid);
    void e.set(next(e.ops), (ops) => putFurniture(manifest.id, fid, ops, fl.generation_id), fid);
  };
  /** The selected piece as the ops leave it (a quick second edit starts from the first one's result). */
  const nowOf = (fid: string, p: Piece): { x: number; y: number; rot: number } => {
    const last = editsFor(fid).ops.at(-1);
    return last?.op === "move" && last.piece === p.id ? last : p;
  };
  const editSelected = (mk: (p: Piece, at: Pt, now: { x: number; y: number; rot: number }) => FurnitureOp | null) => {
    if (!selPiece || !barRoom) return;
    const op = mk(selPiece.piece, innerPoint(barRoom), nowOf(selPiece.floor, selPiece.piece));
    if (op) saveOps(selPiece.floor, (ops) => pushOp(ops, op));
  };
  const turnTo = (rot: number) => editSelected((p, at, now) => ({ op: "move", piece: p.id, at, x: now.x, y: now.y, rot: ((rot % (2 * Math.PI)) + 2 * Math.PI) % (2 * Math.PI) }));
  useEffect(() => {
    allowEdit.current = canEdit && !walking;
    if (!allowEdit.current) {
      pieceEditor.current?.select("", null);
      setRoomCtx(null);
    }
  }, [canEdit, walking]);
  useEffect(() => {
    moveSelected.current = (sel, x, y, rot) => {
      if (!sel.room) return;
      const at = innerPoint(sel.room);
      saveOps(sel.floor, (ops) => pushOp(ops, { op: "move", piece: sel.piece.id, at, x, y, rot }));
    };
  });
  const editBar =
    canEdit && !walking && !measuring && (selPiece || barRoom) ? (
      <FurnitureBar
        piece={selPiece ? { kind: selPiece.piece.kind, model: selPiece.piece.model, source: selPiece.piece.source, rotDeg: Math.round((((nowOf(selPiece.floor, selPiece.piece).rot * 180) / Math.PI) % 360 + 360) % 360) } : null}
        inRoom={!!barRoom}
        canUndo={!!barFloor && (furniture[barFloor]?.length ?? 0) > 0}
        swap={selPiece ? swapOptions(selPiece.piece.kind, catalogue) : []}
        onTurn={(deg) => selPiece && turnTo(nowOf(selPiece.floor, selPiece.piece).rot + (deg * Math.PI) / 180)}
        onAngle={(deg) => turnTo((deg * Math.PI) / 180)}
        onSwap={(o) => editSelected((p, at) => (o.kind === p.kind && o.model === p.model ? null : { op: "swap", piece: p.id, at, kind: o.kind, ...(o.model ? { model: o.model } : {}) }))}
        onDelete={() => {
          if (!selPiece || !barRoom) return;
          setRoomCtx({ floor: selPiece.floor, room: barRoom }); // the bar stays for Undo
          editSelected((p, at) => ({ op: "delete", piece: p.id, at }));
        }}
        onAdd={(kind) => {
          if (!barFloor || !barRoom) return;
          const at = innerPoint(barRoom);
          const spot = pieceEditor.current?.place(barFloor, barRoom, kind, at);
          if (!spot) return setHint("No free spot for it in this room.");
          const id = newPieceId(editsFor(barFloor).ops, []);
          selectAfter.current = { floor: barFloor, id };
          saveOps(barFloor, (ops) => pushOp(ops, { op: "add", id, room_at: at, kind, x: Math.round(spot.x), y: Math.round(spot.y), rot: spot.rot }));
        }}
        onReset={() => barFloor && barRoom && saveOps(barFloor, (ops) => resetRoom(ops, barRoom))}
        onUndo={() => barFloor && saveOps(barFloor, undoOp)}
      />
    ) : null;

  // the pin shows only for a room picked on the shown floor whose label point is known
  const pinned = panel && pickedRoom && pickedRoom.panel === panel && pickedRoom.floor === floorId ? rooms.find((r) => r.id === panel.id) : undefined;
  // the label point comes with the floor's plan overlay (projects only); unknown means no pin
  useEffect(() => {
    pinRoom.current = null;
    if (!pinned || !manifest || !floorId) return;
    let live = true;
    void getPlanOverlay(manifest.id, floorId, fetch, shareToken).then((r) => {
      const p = r.ok ? r.overlay.model.rooms?.find((x) => x.id === pinned.id)?.label_point : undefined;
      if (live && p) pinRoom.current = { floor: floorId, x: p[0], y: p[1], elevationMm: manifest.floors.find((f) => f.id === floorId)?.elevation.value ?? 0 };
    });
    return () => {
      live = false;
    };
  }, [pinned, floorId, manifest, shareToken]);

  // exports are the current state, so not offered while looking at an older version
  const failed = status.startsWith("error");
  const exportTarget = viewing !== null ? null : manifest ? { project: manifest.id } : generationId ? { generation: generationId } : null;
  // Record clip: the canvas as video for up to 20 s, saved on this device; walking keeps working meanwhile
  const [recLeft, setRecLeft] = useState<number | null>(null);
  const [recNote, setRecNote] = useState("");
  const recCtl = useRef<AbortController | null>(null);
  const recDiscard = useRef(false); // leaving the viewer drops the clip instead of downloading it
  useEffect(() => () => { recDiscard.current = true; recCtl.current?.abort(); }, []);
  const record = () => {
    if (recCtl.current) return recCtl.current.abort();
    const canvas = glCanvas.current;
    if (!canvas) return;
    recDiscard.current = false;
    const ctl = (recCtl.current = new AbortController());
    const t0 = Date.now();
    const left = () => Math.max(0, Math.ceil((MAX_MS - (Date.now() - t0)) / 1000));
    setRecLeft(left());
    setRecNote("Recording started. It stops after 20 seconds, or press Record again.");
    const tick = setInterval(() => setRecLeft(left()), 500);
    recordCanvas(canvas, { signal: ctl.signal })
      .then((clip) => { if (recDiscard.current) return; downloadClip(clip, manifest?.name ?? "model"); setRecNote("Clip saved to your downloads."); })
      .catch((e: Error) => setRecNote(e.message))
      .finally(() => { clearInterval(tick); recCtl.current = null; setRecLeft(null); });
  };
  const exportGlb = () => {
    const floors = (target?.loads ?? []).map((l) => ({ url: l.url, offset: buildingRef.current?.floors.find((f) => f.id === l.id)?.offset }));
    setRecNote("Preparing GLB…");
    downloadGlb(floors, manifest?.name ?? "model")
      .then(() => setRecNote("GLB saved to your downloads."))
      .catch((e: Error) => setRecNote(`GLB export failed: ${e.message}`));
  };
  useTabMissing(missing);
  const [genName, setGenName] = useState<string | null>(null); // a standalone model's file name, for its tab
  useEffect(() => {
    if (!generationId) return;
    let live = true;
    void recentGenerations().then((r) => live && r.ok && setGenName(r.items.find((g) => g.generation_id === generationId)?.name ?? null));
    return () => { live = false; };
  }, [generationId]);
  useTabTitle(manifest ? `${manifest.name}${current ? ` / ${current.name}` : ""} (3D)` : genName);
  useTabCrumbs(
    manifest
      ? {
          project: { id: manifest.id, name: manifest.name },
          floor: current ? { name: current.name, href: canEdit ? hrefs.plan(manifest.id, current.id) : undefined } : null,
          room: pickedRoom && pickedRoom.panel === panel && pickedRoom.floor === floorId ? pickedRoom.name : null,
        }
      : null,
  );
  // comments attach to the saved current model, so not while looking at an older version
  const anchorFloor = viewing === null ? manifest?.floors.find((f) => f.id === ((panel && panelFloor) || current?.id)) : undefined;
  useTabAnchor(
    manifest && anchorFloor
      ? { projectId: manifest.id, floorId: anchorFloor.id, floorName: anchorFloor.name, generationId: anchorFloor.generation_id, ...(panel && panelFloor === anchorFloor.id ? { elementId: panel.id, elementLabel: panel.title } : {}) }
      : null,
  );
  useTabElement(failed ? null : panel);
  // the issues come from the canonical model of the selection's own floor (API models only)
  const panelUrl = panel ? (target?.loads.find((l) => l.id === panelFloor) ?? target?.loads[0])?.url : undefined;
  const canonical = useCanonical(inShell && panelUrl?.includes("/artifacts/glb") ? canonicalUrl(panelUrl) : null);
  const panelBody = (
    <>
        {current && (
          <div style={{ marginBottom: 8 }}>
            <b>{current.name}</b> <code>{current.id}</code>: elevation {Number(current.elevation.value.toFixed(3))} mm [
            {PROVENANCE_LABEL[current.elevation.source]}]
          </div>
        )}
        {building && <BuildingStats building={building} active={activeFloor} />}
        <RoomList
          rooms={rooms}
          onSelect={(r) => {
            const p = describeRoom(r, current?.id);
            setPickedRoom({ panel: p, name: r.name, floor: floorId });
            setPanelFloor(floorId);
            setPanel(p);
          }}
        />
        <ProvenanceNote />
        {inShell && (
          <button disabled={walking || !target} onClick={() => setRenderOpen(true)}>
            Render / screenshot…
          </button>
        )}
        <details style={{ marginBottom: 8 }} open={lightingOpen} onToggle={(e) => setLightingOpen(e.currentTarget.open)}>
          <summary>Lighting and sun</summary>
        <LightingPanel
          site={site}
          onSite={setSite}
          droppedLights={droppedLights}
          sunInfo={sunPos ? `Sun: azimuth ${sunPos.azimuth.toFixed(0)} deg, elevation ${sunPos.elevation.toFixed(0)} deg${sunPos.elevation <= 0 ? " (night)" : ""}` : null}
          canSave={canEdit && manifest !== null}
          dirty={siteDirty}
          onSave={saveSite}
          projectId={manifest && viewing === null ? manifest.id : null}
          planFloors={sortFloors(manifest?.floors ?? []).map((f) => ({ id: f.id, name: f.name }))}
          share={shareToken}
          selectedId={selLight}
          onSelect={setSelLight}
          floorName={(id) => manifest?.floors.find((f) => f.id === id)?.name ?? id}
        />
        </details>
        <MetadataPanel panel={panel} />
        {panel && picked && picked.id === panel.id && picked.floor && manifest && (
          <MaterialPicker
            type={picked.type}
            value={materials[materialKey(picked.floor, picked.id)] ?? null}
            disabled={!canEdit}
            onChange={(lib) => changeMaterial(materialKey(picked.floor!, picked.id), lib)}
          />
        )}
        {measuring && (
          <div>
            <b>Viewer measurement (not source data)</b>
            {result ? (
              <div>
                total {result.m.total_mm.toFixed(1)} mm
                <br />
                horizontal {result.m.horizontal_mm.toFixed(1)} mm, vertical {result.m.vertical_mm.toFixed(1)} mm
                <br />
                snap: A {result.a}, B {result.b}
              </div>
            ) : (
              <div>click point A, then point B</div>
            )}
          </div>
        )}
    </>
  );
  // a selection opens the standalone model sheet (the shell shows its own inspector)
  useEffect(() => {
    if (panel && !inShell) queueMicrotask(() => setSheetOpen(true));
  }, [panel, inShell]);
  const openSheet = () => (inShell ? emitOpenInspector() : setSheetOpen(true));
  const name = manifest?.name ?? (target ? (target.stem.startsWith("generation ") ? "Unsaved model" : target.stem) : null);
  const tourLive = !!tour && tour.status !== "done";
  const hasTour = !!target?.loads.some((l) => l.url.includes("/artifacts/glb"));
  const live = !failed && !noGl;
  const transient = !(dims !== null && status.endsWith(dims)) && !status.startsWith("loading") && !status.startsWith("error") ? status : null;
  const notes = [
    compact && measuring ? (result ? `Measured ${(result.m.total_mm / 1000).toFixed(2)} m` : "Tap point A, then point B") : null,
    transient,
    hint,
    bake.busy ?? bake.note,
    recNote,
    walkable === false ? "Walking needs a floor outline; this model has none." : null,
  ].filter((n): n is string => !!n);
  const floorsUi =
    floors.length > 1 ? (
      <div className="vm-section">
        {building && building.floors.length > 1 && <BuildingControls view={view} disabled={walking} onChange={changeView} />}
        <div role="group" aria-label="Floors">
          {floors.map((f) => (
            <button key={f.id} type="button" className="vm-item" data-variant="ghost" disabled={walking} aria-pressed={f.id === floorId} onClick={() => selectFloor(f)}>
              <span>{f.name}</span>
            </button>
          ))}
        </div>
      </div>
    ) : null;
  return (
    <div className={bake.available && bake.light === "eve" ? "viewer-root eve" : "viewer-root"} data-walking={walking || undefined} style={{ position: embedded ? "absolute" : "fixed", inset: 0 }}>
      <div ref={mount} className="viewer-stage" tabIndex={0} /* NOSONAR S6845: the 3D stage takes the keyboard (role application) */ role="application" aria-label={walking ? "3D model, arrow keys or Q and R turn, W A S D move" : "3D model, arrow keys orbit, plus and minus zoom, Home resets"} style={{ width: "100%", height: "100%" }} />
      {live && status.startsWith("loading") && (
        <div className="viewer-loading" aria-hidden="true">
          <BuildMark />
          <span className="viewer-line" data-unknown={progress === null || undefined}>
            <i style={progress === null ? undefined : { scale: `${progress} 1` }} />
          </span>
          <span>{progress === null ? "" : `${Math.round(progress * 100)}%`}</span>
        </div>
      )}
      <p ref={pinEl} key={pinned?.id ?? "none"} className="viewer-pin" aria-hidden="true" hidden>
        {pinned?.name}
        {pinned && <span>{m2(pinned.area)}</span>}
      </p>
      {live && (
        <TopBar
          standalone={!inShell}
          name={name}
          walking={walking}
          info={dims !== null ? <ModelInfo dims={dims} floors={floors} notes={viewerNotes({ surroundings: true, staged, skipped: stagedSkipped, limited: stagedLimited, untrimmed: trimSkipped, droppedEdits })} onSheet={openSheet} /> : null}
          sub={<ViewerNav shared={shared} manifest={manifest} check={manifest ? check : soloCheck} viewing={viewing} standalone={generationId !== null} onSave={saveModel && generationId ? () => saveModel(generationId) : undefined} />}
          shareProject={manifest?.role === "owner" && shared === false && viewing === null ? manifest.id : null}
        />
      )}
      {live && (
        <div className="viewer-stack" data-walking={walking || undefined}>
          {/* one live region that stays mounted, so a note or hint added later is announced */}
          <div role="status" className="viewer-live">
            {status.startsWith("loading") && <span className="sr-only">{`Loading model, ${Math.floor(((progress ?? 0) * 100) / 25) * 25}%`}</span>}
            {walking && (
              <p className="glass viewer-walkhint">
                <span className="fine-only">W A S D or up and down arrows move, left and right arrows turn, drag to look, click the floor to walk there, click a door or press E to open it</span>
                <span className="coarse-only">Stick moves, drag to look, tap the floor to walk there, tap a door to open it</span>
              </p>
            )}
            {notes.map((n) => <p key={n} className="glass viewer-note">{n}</p>)}
          </div>
          {hasTour && tour && (
            <TourControls
              tour={tour}
              floorName={floors.length > 1 ? (current?.name ?? null) : null}
              onStart={() => tourApi.current.start()}
              onPause={() => tourApi.current.pause()}
              onResume={() => tourApi.current.resume()}
              onStop={() => tourApi.current.stop()}
              onJump={(n) => tourApi.current.jump(n)}
            />
          )}
        </div>
      )}
      {walking && (
        <>
          {focused && <WalkStick onMove={moveStick} />}
          {showFps && <output ref={fpsEl} className="walk-fps" data-testid="fps" aria-live="off">-- fps</output>}
        </>
      )}
      {live && (
        <Dock
          walking={walking}
          walkBlocked={walkable === false ? "Walking needs a floor outline; this model has none." : null}
          walkWait={walkable === null}
          onWalk={() => toggleWalk.current()}
          top={top}
          roofPresent={roofPresent}
          roofOn={roofOn && !(cutOn && !walking)}
          ceilingPresent={ceilingPresent}
          ceilingOn={ceilingOn}
          onCeiling={() => {
            setCeilingOn(!ceilingOn);
            setCeiling.current(!ceilingOn);
          }}
          onRoof={() => {
            const cut = cutOn && !walking; // the roof is hidden by Cutaway: asking for it ends the cut
            if (cut) {
              setCutOn(false);
              setCut.current(false);
            }
            setRoofOn(cut || !roofOn);
            setRoof.current(cut || !roofOn);
          }}
          onTop={() => {
            setTopState(!top);
            setTop.current(!top);
          }}
          cutOn={cutOn}
          onCut={() => {
            const back = roofPresent && (cutOn || !roofOn); // leaving Inside always shows the finished house again
            setCutOn(!cutOn && !back);
            setCut.current(!cutOn && !back);
            if (back && !roofOn) {
              setRoofOn(true);
              setRoof.current(true);
            }
          }}
          floorsUi={floorsUi}
          staged={staged}
          stagedOn={stagedOn}
          onStaged={() => {
            setStagedOn(!stagedOn);
            setStagedVisible.current(!stagedOn);
          }}
          style={QUALITY[quality].textures ? style : null}
          onStyle={(v) => {
            setStyle(v);
            styleRef.current = v;
            restyle.current();
          }}
          editBar={editBar}
          furnishAs={current && (emptyRooms[current.id]?.length ?? 0) > 0 ? <FurnishAs key={current.id} floorName={current.name} rooms={emptyRooms[current.id] ?? []} onChoose={canEdit ? chooseRoom : undefined} /> : null}
          surroundingsOn={surroundOn}
          onSurroundings={() => {
            setSurroundOn(!surroundOn);
            surroundRef.current = !surroundOn;
            setSurround.current(!surroundOn);
          }}
          facadeOn={facadeOn}
          onFacade={facadePresent ? () => {
            setFacadeOn(!facadeOn);
            setFacade.current(!facadeOn);
          } : undefined}
          bake={bake}
          onBake={bake.canBake && viewing === null && shared === false ? () => void baker.current?.bake() : undefined}
          onLight={(l: Light) => {
            if (l !== "live" && roofPresent && roofOn) {
              setRoofOn(false);
              setRoof.current(false);
            }
            baker.current?.setLight(l);
          }}
          onLighting={() => {
            setLightingOpen(true);
            openSheet();
          }}
          quality={quality}
          onQuality={setQuality}
          measuring={measuring}
          onMeasure={() => toggleMeasure.current()}
          onTour={hasTour && !tourLive ? () => tourApi.current.start() : undefined}
          savedViews={
            manifest ? (
              <SavedViews
                views={saved}
                floorName={(id) => (floors.length > 1 ? (floors.find((f) => f.id === id)?.name ?? null) : null)}
                walking={walking}
                canEdit={canEdit}
                onGo={(v) => goView.current(v)}
                onSave={(name) => {
                  const at = pose.current();
                  return at ? views.run(manifest.id, () => addViewpoint(manifest.id, { ...at, name })) : Promise.resolve(false);
                }}
                onDelete={(v) => void views.run(manifest.id, () => deleteViewpoint(manifest.id, v.id), v.id)}
              />
            ) : null
          }
          recording={recLeft}
          onRecord={record}
          onRender={target ? () => setRenderOpen(true) : undefined}
          exports={exportTarget && { obj: exportUrl(exportTarget, "obj", shareToken), ifc: exportUrl(exportTarget, "ifc", shareToken), csv: exportUrl(exportTarget, "csv", shareToken), glb: exportGlb }}
        />
      )}
      {noGl ? (
        <main role="alert" className="glass viewer-card">
          <h1>{gpuReset ? "The graphics driver reset several times in a row. Try again, or close other tabs and apps that use the GPU." : "3D could not start in this browser (WebGL is unavailable). Try another browser or turn on hardware acceleration."}</h1>
          <button type="button" data-variant="primary" onClick={() => { setNoGl(false); setGpuReset(false); setAttempt((n) => n + 1); }}>Try again</button>{" "}
          <Link href="/app">Back to projects</Link>
        </main>
      ) : failed ? (
        <main role="alert" className="glass viewer-card">
          <h1>{missing ? "This model could not be found." : `This model could not be shown: ${status.replace(/^error:\s*/, "")}`}</h1>
          {!missing && <button type="button" data-variant="primary" onClick={() => { setMissing(false); setStatus("loading…"); setRetry((n) => n + 1); }}>Retry</button>}{" "}
          {onClose ? <button type="button" onClick={onClose}>Close</button> : <Link href="/app">Back to projects</Link>}
        </main>
      ) : null}
      {inShell ? (
        !failed && (
          <>
            <InspectorPortal>{panelBody}</InspectorPortal>
            <InspectorPortal slot="provenance">
              <ProvenancePanel panel={panel} issues={canonical && canonical.issues} />
            </InspectorPortal>
          </>
        )
      ) : (
        <aside className="viewer-panel glass" aria-label="Model sheet" hidden={failed || !sheetOpen}>
          <div className="viewer-panel-bar">
            <h2 className="viewer-panel-head">Model sheet</h2>
            <button type="button" data-variant="ghost" data-size="s" aria-label="Close model sheet" onClick={() => setSheetOpen(false)}><Icon name="close" /></button>
          </div>
          {panelBody}
        </aside>
      )}
      {renderOpen && (
        <ActiveOnly>
        <RenderPanel
          state={renderState}
          settings={traceSettings}
          onSettings={setTraceSettings}
          onStart={() => renderApi.current.start(traceSettings)}
          onStop={() => renderApi.current.stop()}
          onScreenshot={() => renderApi.current.shot(traceSettings.resolution)}
          onClose={() => {
            renderApi.current.reset();
            setRenderOpen(false);
          }}
        />
        </ActiveOnly>
      )}
    </div>
  );
}
