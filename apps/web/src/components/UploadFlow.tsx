"use client";

import { useEffect, useRef, useState } from "react";
import { addFloorJob, draftJob, generateJob, STAGE_LABEL, type DraftResult, type JobProgress } from "@/lib/jobs";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { convertPdf, createProject, getPresets, getProject, importIfc, isGenerationId, splitUpload, uploadDxf, type Failure, type Issue, type Preflight, type Presets } from "@/lib/api";
import { parseManifest, viewerUrl, type Floor } from "@/lib/project";
import { DEFAULT_CONVENTIONS, getProjectConventions, inspectLayers, listConventions, putProjectConventions, type ConventionsSpec, type LayerRole, type PresetInfo } from "@/lib/conventions";
import { buildRequest, unitsDoubtful, unresolvable, type FormValues } from "@/lib/params";
import { changeTarget, EMPTY_FORM, NO_TARGET, resetForNewFile, restoredFromCache, reviewKey, reviewStale, targetAfterCreate, uploadStep } from "@/lib/upload-state";
import { HELP } from "@/lib/help";
import { focusSelector, type FixAction } from "@/lib/issues";
import { buildSplitRequest, initialRows, type SplitRow } from "@/lib/split";
import { emitProjectsChanged } from "@/lib/shell-events";
import styles from "./dashboard.module.css";
import { ConventionsPanel } from "./ConventionsPanel";
import { IssueList } from "./IssueList";
import { PdfScalePanel } from "./PdfScalePanel";
import type { PdfBody } from "@/lib/pdf-scale";
import { ReviewPanel } from "./ReviewPanel";
import { UploadForm } from "./UploadForm";
import DropZone from "./DropZone";

/** What the shell supplies: the project a tab adds floors to (instead of reading the URL) and what to do with the finished model
 *  (open it as a tab instead of navigating to the viewer page). Without it the flow behaves as a standalone page. */
export type UploadShell = { project: string | null; openModel: (m: { project: string; floor?: string } | { generation: string }) => void };

export function UploadFlow({ shell }: { shell?: UploadShell }) {
  const router = useRouter();
  const done = (m: { project: string; floor?: string } | { generation: string }) => {
    emitProjectsChanged(); // Explorer, Welcome and open project tabs list the new project, floor or model
    if (shell) return shell.openModel(m);
    router.push("generation" in m ? `/viewer?generation=${m.generation}` : viewerUrl(m.project, m.floor));
  };
  const [busy, setBusy] = useState(false);
  const [job, setJob] = useState<JobProgress | null>(null);
  const [pre, setPre] = useState<Preflight | null>(null);
  const [pdf, setPdf] = useState<Preflight | null>(null); // an uploaded PDF waiting for a confirmed scale
  const [form, setForm] = useState<FormValues>(EMPTY_FORM);
  const [errors, setErrors] = useState<string[]>([]);
  const [failure, setFailure] = useState<Failure | null>(null);
  const [blockedIssues, setBlockedIssues] = useState<Issue[] | null>(null);
  const [rows, setRows] = useState<SplitRow[]>([]);
  const [projectName, setProjectName] = useState("");
  const [proj, setProj] = useState(NO_TARGET);
  const [reviewOpen, setReviewOpen] = useState(false); // the review dialog; closing it keeps `review`
  const [review, setReview] = useState<{ draft: DraftResult; key: string } | null>(null);

  const [presets, setPresets] = useState<Presets | null>(null);
  const [conv, setConv] = useState<ConventionsSpec>(DEFAULT_CONVENTIONS);
  const [convInfo, setConvInfo] = useState<{ presets: PresetInfo[]; roles: string[] } | null>(null);
  const [layers, setLayers] = useState<LayerRole[]>([]);
  // back/forward cache: the restored page still shows the previous file name; start over
  useEffect(() => {
    const onShow = (e: PageTransitionEvent) => restoredFromCache(e) && window.location.reload();
    window.addEventListener("pageshow", onShow);
    return () => window.removeEventListener("pageshow", onShow);
  }, []);
  useEffect(() => {
    getPresets().then((r) => r.ok && setPresets(r.presets)); // placeholders only; the backend applies them
    listConventions().then((r) => r.ok && setConvInfo({ presets: r.presets, roles: r.roles }));
  }, []);

  // /new?project=<id> (Add floor on the project page or dashboard): add to that project
  const [missing, setMissing] = useState(false); // /new?project= names a project that does not exist
  const [addingTo, setAddingTo] = useState<{ id: string; name: string } | null>(null);
  useEffect(() => {
    const id = shell ? shell.project : new URLSearchParams(window.location.search).get("project");
    if (!id) return;
    // eslint-disable-next-line react-hooks/set-state-in-effect -- URL read once on mount
    if (!isGenerationId(id)) return setMissing(true);
    getProject(id).then((r) => {
      if (!r.ok && r.kind === "not_found") return setMissing(true);
      const m = r.ok ? parseManifest(r.manifest) : null;
      if (!m) return setFailure(r.ok ? { ok: false, kind: "error", message: "Malformed project.", issues: [] } : r);
      setAddingTo({ id, name: m.name });
      setProj((p) => ({ ...p, on: true, target: id }));
    });
    // eslint-disable-next-line react-hooks/exhaustive-deps -- read once on mount
  }, []);

  // An existing project target brings its saved conventions along (also for a new file).
  const uploadId = pre?.upload_id;
  useEffect(() => {
    const t = proj.target.trim();
    if (proj.on && isGenerationId(t))
      getProjectConventions(t).then((r) => {
        if (r.ok) applyConventions({ preset: r.preset, mapping: r.mapping }, uploadId);
      });
    // eslint-disable-next-line react-hooks/exhaustive-deps -- re-run only when the target or file changes
  }, [proj.on, proj.target, uploadId]);

  // The chosen unit changes how the drawing is read (its size, the floors found): read it again.
  useEffect(() => {
    if (uploadId) applyConventions(conv, uploadId, form.units);
    // eslint-disable-next-line react-hooks/exhaustive-deps -- only when the unit changes
  }, [form.units]);

  // Changing the target clears what depended on the old one (elevation default, conventions).
  function changeProj(next: typeof proj) {
    const r = changeTarget(proj, next);
    setProj(r.proj);
    setErrors([]);
    if (r.resetConventions) applyConventions(DEFAULT_CONVENTIONS);
  }
  // Re-run the preflight under the chosen conventions: the mapping can resolve blocking issues.
  const abort = useRef<AbortController | null>(null); // detaches this view's progress callback when it goes away; the job keeps running and finishes in the job store
  useEffect(() => {
    const c = new AbortController();
    abort.current = c;
    return () => c.abort();
  }, []);
  const inspectSeq = useRef(0);
  const [fileName, setFileName] = useState<string>();
  const [fileSize, setFileSize] = useState<number>();
  async function applyConventions(spec: ConventionsSpec, uploadId = pre?.upload_id, units = form.units) {
    setConv(spec);
    if (!uploadId || pre?.kind === "ifc") return; // layers and units are DXF-only
    const mine = ++inspectSeq.current;
    const r = await inspectLayers(uploadId, spec, fetch, units || undefined);
    if (mine !== inspectSeq.current) return; // a newer mapping or unit change owns the result
    if (!r.ok) return setFailure(r);
    setFailure(null);
    setBlockedIssues(null); // a 409 from an earlier attempt no longer applies under new conventions
    setLayers(r.layers);
    setPre((cur) => (cur && cur.upload_id === uploadId ? { ...cur, issues: r.issues, needs: r.needs, floor_candidates: r.floor_candidates } : cur));
    setRows((cur) => (cur.length === r.floor_candidates.length ? cur : initialRows(r.floor_candidates)));
  }

  // a drop skips the picker's accept list, so check the same list here
  function choose(file: File | undefined) {
    if (!file) return;
    if (!/\.(dxf|dwg|ifc|pdf)$/i.test(file.name)) return setFailure({ ok: false, issues: [], kind: "rejected", message: "Choose a .dxf, .dwg, .ifc or .pdf file." });
    setFileName(file.name);
    setFileSize(file.size);
    onFile(file);
  }

  async function onFile(file: File | undefined) {
    if (!file) return;
    setBusy(true);
    setPre(null);
    setPdf(null);
    setFailure(null);
    setBlockedIssues(null);
    setReview(null);
    setErrors([]);
    // everything typed or chosen for the previous file goes; a ?project= target stays
    const fresh = resetForNewFile(proj, addingTo !== null);
    setForm(fresh.form);
    setProjectName(fresh.projectName);
    setProj(fresh.proj);
    setLayers([]);
    const r = await uploadDxf(file);
    setBusy(false);
    if (r.ok && r.kind === "pdf") setPdf(r);
    else if (r.ok) {
      setPre(r);
      setRows(initialRows(r.floor_candidates ?? []));
      setConv(DEFAULT_CONVENTIONS);
      // an existing project's conventions are loaded by the effect above instead
      if (r.kind !== "ifc" && !(fresh.proj.on && isGenerationId(fresh.proj.target.trim()))) applyConventions(DEFAULT_CONVENTIONS, r.upload_id);
    } else setFailure(r);
  }

  async function onSplit() {
    if (!pre) return;
    const req = buildSplitRequest(pre, form, rows, projectName);
    if (!req.ok) return setErrors(req.errors);
    setErrors([]);
    setFailure(null);
    setBlockedIssues(null);
    setBusy(true);
    const r = await splitUpload(pre.upload_id, { ...req.body, conventions: conv });
    setBusy(false);
    if (r.ok && abort.current?.signal.aborted) return; // the user left: the Done toast opens it
    if (r.ok) done({ project: r.project_id });
    else if (r.kind === "blocked") setBlockedIssues(r.issues);
    else setFailure(r);
  }

  async function onConvertPdf(body: PdfBody) {
    if (!pdf) return;
    setFailure(null);
    setBusy(true);
    const r = await convertPdf(pdf.upload_id, body);
    setBusy(false);
    if (!r.ok) return setFailure(r);
    setPre(r); // from here it is a DXF upload: layer mapping, units, floors
    setRows(initialRows(r.floor_candidates ?? []));
    setConv(DEFAULT_CONVENTIONS);
    applyConventions(DEFAULT_CONVENTIONS, r.upload_id);
  }

  async function onImportIfc() {
    if (!pre) return;
    if (!projectName.trim()) return setErrors(["Project name is required."]);
    setErrors([]);
    setFailure(null);
    setBusy(true);
    const r = await importIfc(pre.upload_id, projectName.trim());
    setBusy(false);
    if (r.ok) done({ project: r.project_id });
    else if (r.kind === "blocked") setBlockedIssues(r.issues);
    else setFailure(r);
  }

  async function onGenerate() {
    if (!pre) return;
    const req = buildRequest(pre, form);
    if (!req.ok) {
      setErrors(req.errors);
      return;
    }
    const elev = proj.elevation.trim() === "" ? undefined : Number(proj.elevation);
    if (proj.on) {
      const errs = [];
      if (!proj.target.trim()) errs.push("Project: enter an existing project id or a new project name.");
      if (!proj.floorName.trim()) errs.push("Floor name is required.");
      if (elev !== undefined && !Number.isFinite(elev)) errs.push("Floor elevation (mm) must be a number, or empty for the default.");
      if (errs.length) return setErrors(errs);
    }
    setErrors([]);
    setFailure(null);
    setBlockedIssues(null);
    setBusy(true);
    let r;
    let target = "";
    if (proj.on) {
      const t = proj.target.trim();
      let pid = t;
      if (!isGenerationId(t)) {
        // not a project id: treat it as the name of a new project
        const c = await createProject(t);
        if (!c.ok) {
          setBusy(false);
          return setFailure(c);
        }
        pid = c.project_id;
        emitProjectsChanged(); // the project exists even if a later step fails
        setProj((p) => targetAfterCreate(p, pid)); // a retry joins this project, it does not create another
      }
      target = pid;
      // always saved on the project (a reset to AIA included), so this and later floors use them
      const saved = await putProjectConventions(pid, conv);
      if (!saved.ok) {
        setBusy(false);
        return setFailure(saved);
      }
      r = await addFloorJob(pid, { ...req.params, floor_name: proj.floorName.trim(), ...(elev === undefined ? {} : { elevation: elev }) }, setJob, undefined, undefined, abort.current?.signal);
      if (r.ok) setProj({ ...proj, target: pid }); // keep the id so the next floor joins it
    } else r = await generateJob({ ...req.params, conventions: conv }, setJob, undefined, undefined, abort.current?.signal);
    setBusy(false);
    setJob(null);
    if (r.ok) done("floor" in r ? { project: target, floor: (r.floor as Floor).id } : { generation: r.generation_id });
    else if (r.kind === "blocked") setBlockedIssues(r.issues);
    else setFailure(r);
  }

  const inputs = { form, rows, conv, projectName, proj };
  // Review: a draft read of the upload that stores nothing; Accept runs the normal generate/split calls.
  async function onReview() {
    if (!pre) return;
    const split = (pre.floor_candidates?.length ?? 0) >= 2;
    let body;
    if (split) {
      const req = buildSplitRequest(pre, form, rows, projectName);
      if (!req.ok) return setErrors(req.errors);
      const { project_name: _name, ...rest } = req.body; // the draft names no project
      void _name;
      body = { ...rest, conventions: conv };
    } else {
      const req = buildRequest(pre, form);
      if (!req.ok) return setErrors(req.errors);
      const { upload_id: _id, ...rest } = req.params; // the URL names the upload
      void _id;
      body = { ...rest, conventions: conv };
    }
    setErrors([]);
    setFailure(null);
    setBlockedIssues(null);
    setBusy(true);
    const r = await draftJob(pre.upload_id, body, setJob, undefined, undefined, abort.current?.signal);
    setBusy(false);
    setJob(null);
    if (r.ok) {
      setReview({ draft: r, key: reviewKey(inputs) });
      setReviewOpen(true);
    }
    else setFailure(r);
  }

  // Fix action: open what hides the control, then focus it (after React has rendered the open state).
  function onFix(a: FixAction) {
    const el = document.querySelector<HTMLElement>(focusSelector(a));
    for (let d = el?.closest("details"); d; d = d.parentElement?.closest("details") ?? null) d.open = true;
    el?.focus();
    el?.scrollIntoView?.({ block: "center" });
  }

  // a failed Create (or a block) is shown on the page, so the dialog gives way to it
  const dialogOpen = reviewOpen && !failure && !blockedIssues;
  const splitting = (pre?.floor_candidates?.length ?? 0) >= 2;
  const setRow = (i: number, patch: Partial<SplitRow>) => setRows(rows.map((r, j) => (j === i ? { ...r, ...patch } : r)));
  const shown = blockedIssues ?? pre?.issues ?? [];
  const blocked = unresolvable(shown, unitsDoubtful({ issues: shown }));

  if (missing)
    return (
      <main className={styles.page}>
        <h1>Project not found</h1>
        <p role="alert">This project could not be found.</p>
        <Link href="/app">Back to projects</Link>
      </main>
    );
  return (
    <main className={styles.upload}>
      <h1>{addingTo ? `Add a floor to ${addingTo.name}` : "Turn a floor plan into a 3D model"}</h1>
      <p role="status"><strong>{uploadStep(pre !== null, busy, addingTo !== null, review !== null && !reviewStale(review.key, inputs))}</strong></p>
      {/* the status line above says the same in words */}
      <ol className={styles.rail} aria-hidden="true">
        {["Choose", "Check", "Review", "Build"].map((l, i) => (
          <li key={l} data-label={l} data-on={i === (!pre ? (busy ? 1 : 0) : review === null ? 1 : busy ? 3 : 2) || undefined} />
        ))}
      </ol>
      <DropZone label="Floor plan file" accept=".dxf,.dwg,.ifc,.pdf" disabled={busy} file={fileName} size={fileSize} onFile={choose} />
      {busy && <span className="viewer-line" data-unknown={!job || undefined} aria-hidden="true"><i style={job ? { scale: `${job.progress / 100} 1` } : undefined} /></span>}
      {busy && (
        <p role="status">
          {job && "Large drawings can take a minute; keep this page open. "}
          {job ? `${STAGE_LABEL[job.stage] ?? job.stage} (${job.progress}%)` : "Working…"}
          {job && <progress max={100} value={job.progress} style={{ marginLeft: 8 }} />}
        </p>
      )}
      {failure && (
        <p role="alert" className="error-text">
          <strong>{failure.kind === "rejected" ? "File rejected:" : "Error:"}</strong> {failure.message}
        </p>
      )}
      {pdf && !pre && <PdfScalePanel key={pdf.upload_id} pages={pdf.pages ?? []} busy={busy} onConvert={onConvertPdf} />}
      {pdf && pre && <p><button type="button" disabled={busy} onClick={() => setPre(null)}>Change page or scale</button></p>}
      {pre?.kind === "ifc" && (
        <>
          <h2>What we found</h2>
          <IssueList issues={shown} />
          <p>Storeys (each becomes a floor; names, elevations and sizes come from the file):</p>
          <ul>{(pre.storeys ?? []).map((s) => <li key={s.key}>{s.name}{s.elevation === null ? "" : `, elevation ${s.elevation} mm`}</li>)}</ul>
          {errors.map((e) => <p key={e} role="alert" className="error-text">{e}</p>)}
          <label>Project name <input value={projectName} maxLength={100} onChange={(e) => setProjectName(e.target.value)} /></label>{" "}
          <button disabled={busy || shown.some((i) => i.severity === "blocking")} onClick={onImportIfc}>Import IFC</button>
          {shown.some((i) => i.severity === "blocking") && <p>Fix the blocking issues in the file and upload it again.</p>}
        </>
      )}
      {pre && pre.kind !== "ifc" && (
        <>
          {!dialogOpen && (
            <>
              <h2>What we found</h2>
              <IssueList issues={shown} />
            </>
          )}
          <UploadForm
            pre={pre}
            form={form}
            setForm={setForm}
            presets={presets}
            rows={rows}
            setRow={setRow}
            projectName={projectName}
            setProjectName={setProjectName}
            proj={proj}
            setProj={changeProj}
            extra={convInfo && (
              <>
                <p><small title={HELP.conventions}>Line names (layer conventions): choose which lines are the walls. The standard names work as they are; change them only if your drawing uses other names. This drawing has {pre.inventory.layers.length} layers: {pre.inventory.layers.join(", ")}.</small></p>
                <ConventionsPanel spec={conv} setSpec={applyConventions} presets={convInfo.presets} roles={convInfo.roles} layers={layers} disabled={busy} />
              </>
            )}
            errors={errors}
            addingTo={addingTo !== null}
            reviewed={review !== null && !reviewStale(review.key, inputs)}
            onShowReview={() => setReviewOpen(true)}
            disabled={busy || blocked.length > 0}
            onSubmit={onReview}
          />
          {review && dialogOpen && <ReviewPanel draft={review.draft} stale={reviewStale(review.key, inputs)} busy={busy} onClose={() => setReviewOpen(false)} progress={busy && <p role="status">{job ? `${STAGE_LABEL[job.stage] ?? job.stage} (${job.progress}%)` : "Working…"}</p>} onFix={onFix} onRerun={onReview} onAccept={splitting ? onSplit : onGenerate} />}
          {blocked.length > 0 && <p>Fix the blocking issues in the drawing and upload it again.</p>}
        </>
      )}
    </main>
  );
}
