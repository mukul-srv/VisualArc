import { renderToStaticMarkup } from "react-dom/server";
import { expect, test } from "vitest";
import { AccessPanel, pendingCopy } from "./AccessPanel";

test("sharing panel shows a loading status until access info arrives", () => {
  const html = renderToStaticMarkup(<AccessPanel projectId={"a".repeat(32)} />);
  expect(html).toContain('role="status">Loading…');
});

test("remove asks first and names the person", () => {
  const c = pendingCopy({ kind: "remove", email: "ann@example.com" });
  expect(c.text).toContain("Remove ann@example.com from this project?");
  expect(c.confirmLabel).toBe("Remove");
});

test("revoke link warns that old links stop working", () => {
  const c = pendingCopy({ kind: "revoke" });
  expect(c.text).toContain("Revoke link? People with the old link lose access.");
  expect(c.confirmLabel).toBe("Revoke link");
});
