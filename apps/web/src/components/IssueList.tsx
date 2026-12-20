import type { Issue } from "../lib/api";
import { groupIssues, type FixAction, LEVEL_LABEL, locations, summarize, summaryLine, type IssueGroup } from "../lib/issues";
import { Hint } from "./Hint";
import Icon from "./Icon";

const COLOR = { error: "var(--danger)", warning: "var(--warn)", info: "var(--info)" } as const;
const ICON = { error: "alert", warning: "warning", info: "info" } as const;
const INFO_HELP = "Info items are notes about values the engine assumed or inferred (for example assumed defaults). They are listed here, none are hidden.";

function Items({ issues }: { issues: Issue[] }) {
  return (
    <ul>
      {issues.map((i, n) => {
        const locs = locations(i);
        return (
          <li key={`${n}-${i.message}`}>
            {i.message}{" "}
            {i.suggestions?.map((x) => <strong key={`${x.kind}:${x.value}`}> Suggested (not applied): {x.label}. </strong>)}
            {locs.length > 0 ? (
              <details style={{ display: "inline" }}>
                <summary style={{ display: "inline", cursor: "pointer" }}>
                  <small>{locs.length} {locs.length === 1 ? "location" : "locations"}</small>
                </summary>{" "}
                <small>{locs.join(", ")}</small>
              </details>
            ) : (
              <small>(not tied to one drawing element)</small>
            )}
          </li>
        );
      })}
    </ul>
  );
}

function Group({ g, open, onFix }: { g: IssueGroup; open?: boolean; onFix?: (a: FixAction) => void }) {
  return (
    <details open={open} className="issue-group">
      <summary style={{ cursor: "pointer", color: COLOR[g.level] }}>
        <Icon name={ICON[g.level]} />{" "}
        <strong>{LEVEL_LABEL[g.level]}:</strong> {g.title} ({g.issues.length}) <span className="sr-only">code {g.code}</span>
        {g.tag && <> <span className="chip" data-tag={g.tag} style={{ marginLeft: 6, padding: "0 8px", font: "12px/18px var(--ui)", borderRadius: 999, border: "1px solid var(--ink-2)", color: "var(--ink-2)" }}>{g.tag}</span></>}
      </summary>
      <p style={{ margin: "4px 0" }}>{g.help}</p>
      {onFix && g.action && <button data-variant="ghost" data-size="s" onClick={() => onFix(g.action!)}>{g.action.label}</button>}
      <Items issues={g.issues} />
    </details>
  );
}

// Errors (blocking issues) stay open and visible; warnings and info sit in one collapsed
// accordion, grouped by what they mean. Presentation only: every issue is listed in its group.
export function IssueList({ issues, onFix }: { issues: Issue[]; onFix?: (a: FixAction) => void }) {
  if (!issues.length) return <p>No issues found.</p>;
  const groups = groupIssues(issues);
  const s = summarize(issues);
  const errors = groups.filter((g) => g.level === "error");
  const warns = groups.filter((g) => g.level === "warning");
  const infos = groups.filter((g) => g.level === "info");
  const restLine = summaryLine({ ...s, error: 0 });
  return (
    <div role="region" aria-label="Issues">
      <p role="status"><strong>{summaryLine(s)}</strong></p>
      {errors.length > 0 && (
        <section aria-label="Blocking issues">
          <h3>Blocking issues ({s.error}): generation is not possible until resolved</h3>
          {errors.map((g) => <Group key={`${g.level}:${g.code}`} g={g} open onFix={onFix} />)}
        </section>
      )}
      {warns.length + infos.length > 0 && (
        <details>
          <summary style={{ cursor: "pointer" }}>Warnings and notes ({restLine})</summary>
          {warns.map((g) => <Group key={`${g.level}:${g.code}`} g={g} onFix={onFix} />)}
          {infos.length > 0 && (
            <div style={{ display: "flex", alignItems: "flex-start", gap: 4 }}>
              <details className="issue-info" style={{ flex: 1 }}>
                <summary style={{ cursor: "pointer" }}>
                  <Icon name="info" /> {s.info} info
                </summary>
                {infos.map((g) => <Group key={`${g.level}:${g.code}`} g={g} onFix={onFix} />)}
              </details>
              <Hint text={INFO_HELP} />
            </div>
          )}
        </details>
      )}
    </div>
  );
}
