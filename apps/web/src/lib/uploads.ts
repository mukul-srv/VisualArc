import { send, type Result } from "./api";

export type StoredUpload = { id: string; filename: string | null; created_at: string };

/** Uploads no model was built from yet: the ones that count towards the per-account cap. */
export const listUploads = (f: typeof fetch = fetch): Promise<Result<{ uploads: StoredUpload[] }>> =>
  send(() => f("/api/v1/uploads", { credentials: "include" }));

/** null when removed, else the reason. */
export const deleteUpload = async (id: string, f: typeof fetch = fetch): Promise<string | null> => {
  try {
    const res = await f(`/api/v1/uploads/${id}`, { method: "DELETE", credentials: "include" });
    if (res.ok || res.status === 404) return null; // already gone
    const detail = (await res.json().catch(() => null))?.detail;
    return typeof detail === "string" ? detail : "Could not delete the upload. Try again.";
  } catch {
    return "Could not delete the upload. Try again.";
  }
};
