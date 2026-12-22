import { renderToStaticMarkup } from "react-dom/server";
import { expect, test } from "vitest";
import { ConsentDialog, ConsentGate } from "./ConsentGate";

const user = { id: "u", email: "a@b.co", display_name: "A", has_password: true };

test("the dialog shows only when the API says consent is stale", () => {
  expect(renderToStaticMarkup(<ConsentGate user={{ ...user, consent_current: false }} />)).toContain("I agree");
  expect(renderToStaticMarkup(<ConsentGate user={{ ...user, consent_current: true }} />)).toBe("");
  expect(renderToStaticMarkup(<ConsentGate user={{ ...user }} />)).toBe("");
  expect(renderToStaticMarkup(<ConsentGate user={null} />)).toBe("");
});

test("the dialog links the notice and shows a save error", () => {
  const html = renderToStaticMarkup(<ConsentDialog busy={false} error="Could not save" onAccept={() => {}} />);
  expect(html).toContain('href="/privacy"');
  expect(html).toContain('role="alert"');
});
