import { expect, test } from "vitest";
import type { Issue } from "./api";
import { questions } from "./mascot-context";
import { describeRoom } from "./selection";

const issue = (code: string, severity: Issue["severity"]): Issue => ({ code, severity, message: code, sources: [] });

test("questions depend on the tab and the selection", () => {
  expect(questions({ kind: "welcome", issues: [], element: null })).toEqual([]);
  expect(questions({ kind: "model", issues: [], element: null }).map((q) => q.label)).toEqual(["What is wrong here?"]);
});

test("the issue answer counts what the Issues panel lists, and does not call an empty list correct", () => {
  const [q] = questions({ kind: "plan", issues: [issue("degenerate_segment", "warning"), issue("degenerate_segment", "warning"), issue("no_walls", "blocking")], element: null });
  expect(q.answer[0]).toBe("The Issues panel lists 1 error, 2 warnings.");
  expect(q.answer[1]).toMatch(/^Error: /);
  expect(q.answer[2]).toMatch(/^Warning: Zero-length lines \(2\)\./);
  expect(questions({ kind: "plan", issues: [], element: null })[0].answer[0]).toContain("does not mean");
});

test("the element answer states each recorded source tag, nothing for untagged values", () => {
  const room = describeRoom({ id: "r1", name: "Hall", name_source: "defaulted", area: { value: 4e6, unit: "mm2", source: "inferred" }, label_sources: [] }, "f1");
  const q = questions({ kind: "welcome", issues: [], element: room })[0];
  expect(q.id).toBe("ask.element");
  expect(q.answer).toHaveLength(3);
  expect(q.answer[1]).toContain("Name: Hall");
  expect(q.answer[1]).toContain("A default value was used.");
  expect(questions({ kind: "welcome", issues: [], element: { ...room, rows: [] } })[0].answer[1]).toBe("The model records no source tag for its values.");
});
