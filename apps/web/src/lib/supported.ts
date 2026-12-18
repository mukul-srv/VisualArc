// Single source for the supported-input copy: the /supported page and the upload "?" both read it.

export const FORMATS = [
  { name: "DXF", note: "Reads best." },
  { name: "DWG", note: "Converted to DXF first. The conversion is not always reliable; check the result." },
  { name: "PDF", note: "Vector PDF only. The scale is confirmed before building." },
  { name: "IFC", note: "Imported as a model; layers and units do not apply." },
  { name: "Picture or scan", note: "Walls are suggested; you confirm each one or trace by hand." },
];

export const READS_WELL = [
  "Walls, doors and windows on named layers",
  "Closed room outlines",
  "A known unit or a confirmed scale",
];

// Mirrors services/api/src/api/engine/settings.py (max_entities, max_wall_segments, max_ifc_elements).
// supported.test.ts fails if they drift apart.
export const ENGINE_LIMITS = { maxEntities: 20000, maxWallSegments: 600, maxIfcElements: 2000 };

export const LIMITS = [
  `Drawings with more than ${ENGINE_LIMITS.maxEntities.toLocaleString("en-US")} lines and shapes, or ${ENGINE_LIMITS.maxWallSegments} wall lines, are refused.`,
  "Open outlines leave rooms out.",
  "Some drawings ask for the scale before they build.",
];

// Corpus rerun on 2026-12-14 (18 local drawings, full = built with every labelled room closed). Update when the corpus is rerun.
export const MEASURED = {
  files: 18,
  mix: "8 DXF, 4 DWG, 3 PDF, 3 pictures",
  full: 15,
  partial: 0,
  notRead: 3,
};
