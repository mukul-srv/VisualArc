import { renderToStaticMarkup } from "react-dom/server";
import { expect, test } from "vitest";
import type { Finding } from "../lib/findings";
import { CheckMark } from "./CheckMark";
import { FindingPins, FindingsList } from "./PlanFindings";

const f = (message: string, confirmed_by: string | null = null): Finding => ({ code: "c", message, position: [100, 100], handles: [], confirmed_by });
const noop = () => {};
const list = (o: Partial<Parameters<typeof FindingsList>[0]> = {}) =>
  renderToStaticMarkup(<FindingsList check={{ status: "to_check", open: 2, confirmed: 1 }} open={[f("One"), f("Two")]} confirmed={[f("Old", "e1")]} answers={[[{ label: "Wall", ops: [] }], []]}
    allOps={[]} sel={0} onSel={noop} onAnswer={noop} onUndo={noop} dirty={false} busy={false} region={{ current: null }} {...o} />);

test("mark: the words carry the status; confirmed findings count apart, and a visitor is not told 'you'", () => {
  expect(renderToStaticMarkup(<CheckMark check={{ status: "checked", open: 0, confirmed: 0 }} />)).toContain(">Checked<");
  const c = { status: "to_check", open: 3, confirmed: 2 } as const;
  expect(renderToStaticMarkup(<CheckMark check={c} />)).toMatch(/>3 to check<.*2 confirmed by you/);
  expect(renderToStaticMarkup(<CheckMark check={c} mine={false} />)).toContain("2 confirmed by hand");
});

test("list: every finding has its own answers and Ignore, confirmed ones an Undo; there is no answer for all", () => {
  const h = list();
  expect(h.match(/>Ignore</g)).toHaveLength(2);
  expect(h.match(/>Wall</g)).toHaveLength(1);
  expect(h).toContain('aria-label="Answer finding 2"');
  expect(h).toContain('aria-label="Undo: Old"');
  expect(h).not.toMatch(/ all\b/i);
  expect(h).not.toContain("disabled");
});

test("answers wait for unsaved edits", () => {
  const h = list({ dirty: true });
  expect(h).toContain("Save your changes to answer.");
  expect(h.match(/disabled=""/g)).toHaveLength(4);
});

test("pins carry the list's numbers and leave with what is out of sight", () => {
  const pins = (offX: number) => renderToStaticMarkup(<FindingPins open={[f("One")]} view={{ scale: 1, offX, offY: 300, height: 400 }} size={{ w: 400, h: 400 }} sel={0} onSel={noop} />);
  expect(pins(0)).toMatch(/aria-pressed="true" aria-label="Finding 1: One"/);
  expect(pins(900)).toBe("");
});
