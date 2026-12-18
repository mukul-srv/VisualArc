"use client";

import { useState } from "react";
import { buildPdfBody, EMPTY_PDF_FORM, type PdfBody, type PdfPage, type PdfScaleForm } from "@/lib/pdf-scale";
import { Hint } from "./Hint";
import { RatioRow } from "./ScaleFields";

type Props = { pages: PdfPage[]; busy: boolean; onConvert: (body: PdfBody) => void };

/** A PDF has no units: the user picks the page and confirms a scale. Suggestions (from a note or the
 *  dimension text) only fill the field; nothing is converted until the confirmation box is ticked. */
export function PdfScalePanel({ pages, busy, onConvert }: Props) {
  const usable = pages.filter((p) => !p.raster_only && !p.too_complex);
  const [f, setF] = useState<PdfScaleForm>({ ...EMPTY_PDF_FORM, page: usable[0]?.number ?? 1 });
  const [errors, setErrors] = useState<string[]>([]);
  const page = pages.find((p) => p.number === f.page);
  const why = !page ? "this page does not exist" : page.raster_only ? "it is a picture with no lines to read" : page.too_complex ? "it has too many lines" : null;
  const set = (patch: Partial<PdfScaleForm>) => setF({ ...f, ...patch });
  const submit = () => {
    const r = buildPdfBody(f);
    setErrors(r.ok ? [] : r.errors);
    if (r.ok) onConvert(r.body);
  };
  return (
    <section aria-label="PDF scale">
      <h2>PDF scale <Hint text="A PDF has no real-world units. Choose the page and the scale printed on your drawing (like 1:100), or use the suggested one. The model is only as accurate as this scale." /></h2>
      {pages.length > 1 && (
        <label>
          Page{" "}
          <select value={f.page} disabled={busy} onChange={(e) => set({ page: Number(e.target.value), ratio: "" })}>
            {pages.map((p) => (
              <option key={p.number} value={p.number} disabled={p.raster_only || p.too_complex}>
                {p.number}: {p.raster_only ? "scanned image (not supported yet)" : p.too_complex ? `too complex (${p.vector_objects} vector objects)` : `${p.vector_objects} vector objects`}
              </option>
            ))}
          </select>
        </label>
      )}
      {page && page.groups.length > 0 && (
        <p><small>Line groups on this page (by colour and width; you map them to walls, floors and so on next): {page.groups.map((g) => `${g.layer} (${g.objects})`).join(", ")}</small></p>
      )}
      {page && page.images > 0 && <p role="note"><small>{page.images} image(s) on this page are not reconstructed.</small></p>}
      {page && page.scale_candidates.length === 0 && <p>No scale was found in this page.<Hint text="Enter the scale printed on the drawing." /></p>}
      {page?.scale_candidates.map((c) => (
        <p key={`${c.source}-${c.ratio}`}>
          Suggested 1:{Number(c.ratio.toFixed(2))} (
          {c.source === "note" ? `from the note "${c.text}"` : `from ${c.count} dimensions: ${c.text}`}){" "}
          <button type="button" disabled={busy} onClick={() => set({ mode: "ratio", ratio: String(Number(c.ratio.toFixed(2))) })}>Use this</button>
        </p>
      ))}
      <fieldset disabled={busy}>
        <legend>Scale</legend>
        <RatioRow checked={f.mode === "ratio"} value={f.ratio} onPick={() => set({ mode: "ratio" })} onChange={(ratio) => set({ mode: "ratio", ratio })} />
      </fieldset>
      <label>
        <input type="checkbox" checked={f.confirmed} onChange={(e) => set({ confirmed: e.target.checked })} /> I confirm this scale is correct
      </label>
      {errors.map((e) => <p key={e} role="alert" className="error-text">{e}</p>)}
      {usable.length === 0 && <p role="alert">No page of this PDF can be converted: none has readable lines.</p>}
      {usable.length > 0 && why && <p role="alert">Page {f.page} cannot be converted: {why}. Choose another page.</p>}
      <p><button type="button" disabled={busy || why !== null} onClick={submit}>Convert page {f.page}</button></p>
    </section>
  );
}
