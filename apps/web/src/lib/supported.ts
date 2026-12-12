// Single source for the supported-input copy: the /supported page and the upload "?" both read it.

export const FORMATS = [
  { name: "DXF", note: "Reads best." },
  { name: "DWG", note: "Converted to DXF first. The conversion is not always reliable; check the result." },
  { name: "PDF", note: "Vector PDF only. The scale is confirmed before building." },
  { name: "Picture or scan", note: "Traced by hand. Nothing is detected." },
];

export const READS_WELL = [
  "Walls, doors and windows on named layers",
  "Closed room outlines",
  "A known unit or a confirmed scale",
];

export const LIMITS = [
  "Vector PDFs with more than 5000 vector objects are refused.",
  "Open outlines leave rooms out.",
  "Some drawings ask for the scale before they build.",
];

// shortcut: placeholder values from docs/implementation/r5-corpus.md (S1 baseline), rerun in S6 and replace.
export const MEASURED = {
  files: 18,
  mix: "8 DXF, 4 DWG, 3 PDF, 3 pictures",
  full: 7,
  partial: 2,
  notRead: 9,
};
