// Canned answers for the mascot (no LLM): built only from what the shell already shows for the focused tab, so an answer
// can never say more than the Issues panel and the Provenance tab do.
import type { Issue } from "./api";
import { groupIssues, LEVEL_LABEL, summarize, summaryLine } from "./issues";
import { whySource } from "./provenance-why";
import { PROVENANCE_LABEL, type Panel } from "./selection";
import type { TabKind } from "./tabs";

export type MascotContext = { kind: TabKind | null; issues: Issue[]; element: Panel | null };
export type Question = { id: string; label: string; answer: string[] };

function issueAnswer(issues: Issue[]): string[] {
  if (!issues.length) return ["The Issues panel lists no issues for this tab. That does not mean the model was checked and found correct."];
  return [`The Issues panel lists ${summaryLine(summarize(issues))}.`, ...groupIssues(issues).map((g) => `${LEVEL_LABEL[g.level]}: ${g.title} (${g.issues.length}). ${g.help}`)];
}

function elementAnswer(p: Panel): string[] {
  const tagged = p.rows.flatMap((r) => (r.provenance ? [`${r.label}: ${r.value} (${PROVENANCE_LABEL[r.provenance] ?? r.provenance}). ${whySource(r.provenance)}`] : []));
  return [`${p.title} ${p.id}, from the saved model.`, ...(tagged.length ? tagged : ["The model records no source tag for its values."])];
}

export function questions({ kind, issues, element }: MascotContext): Question[] {
  const out: Question[] = [];
  if (kind === "plan" || kind === "model" || issues.length) {
    out.push({ id: "ask.issues", label: kind === "plan" ? "What is wrong with this floor?" : "What is wrong here?", answer: issueAnswer(issues) });
  }
  if (element) out.push({ id: "ask.element", label: "Where do the selected element's values come from?", answer: elementAnswer(element) });
  return out;
}
