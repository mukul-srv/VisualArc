const HEX32 = /^[0-9a-f]{32}$/;

/** A picture dropped on the upload page is traced, not read as a drawing. */
export const isImageFile = (name: string) => /\.(png|jpe?g)$/i.test(name);

/** The server rejects a scanned PDF with text that points to tracing by hand. */
export const needsTrace = (message: string) => /traced by hand|trace a floor/i.test(message);

/** Shown when several files are dropped at once; only the first is used. */
export const dropNotice = (files: ArrayLike<{ name: string }>) => (files.length > 1 ? `One file at a time: using ${files[0].name}` : null);

/** The picker value: the id of an existing project, or "" for a new one (the target is then its name). */
export const existingProjectId = (target: string) => (HEX32.test(target.trim()) ? target.trim() : "");
