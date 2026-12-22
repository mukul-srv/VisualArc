import { deleteProject } from "./projects";

/** A project the trace dialog made for this trace is removed again when no floor came of it, so Cancel leaves no empty project behind. */
export async function discardEmptyProject(created: string | null, floorAdded: boolean, remove: (id: string) => Promise<{ ok: boolean }> = deleteProject): Promise<boolean> {
  if (!created || floorAdded) return false;
  return (await remove(created)).ok;
}
