import { renderToStaticMarkup } from "react-dom/server";
import { expect, test } from "vitest";
import { AuthFormView, OAUTH_ERRORS } from "./AuthForm";

const base = { next: "/viewer", errors: [] as string[] };

test("login form has labelled email and password fields", () => {
  const html = renderToStaticMarkup(<AuthFormView mode="login" providers={{ github: false, google: false }} {...base} />);
  expect(html).toMatch(/<label>\s*Email\s*<input[^>]*type="email"/);
  expect(html).toMatch(/<label>\s*Password\s*<span[^>]*>\s*<input[^>]*type="password"/);
  expect(html).toContain('href="/register?next=%2Fviewer"');
});

test("only configured providers get a button", () => {
  const html = renderToStaticMarkup(<AuthFormView mode="login" providers={{ github: true, google: false }} {...base} />);
  expect(html).toContain("Continue with GitHub");
  expect(html).toContain('href="/api/v1/auth/oauth/github/login?next=%2Fviewer"');
  expect(html).not.toContain("Google");
  const none = renderToStaticMarkup(<AuthFormView mode="login" providers={{ github: false, google: false }} {...base} />);
  expect(none).not.toContain("Continue with");
});

test("register form adds a name field and a minimum password length; errors are announced", () => {
  const html = renderToStaticMarkup(
    <AuthFormView mode="register" providers={{ github: false, google: true }} next="/" errors={["bad"]} />,
  );
  expect(html).toContain("Display name");
  expect(html).toContain('minLength="10"');
  expect(html).toContain('role="alert"');
  expect(html).toContain("Continue with Google");
});

test("oauth callback error codes map to readable messages", () => {
  expect(OAUTH_ERRORS.email_exists).toBe("An account with this email exists. Sign in with your password.");
});

test("a pending email shows the code step instead of the credentials", () => {
  const html = renderToStaticMarkup(
    <AuthFormView mode="register" providers={{ github: false, google: true }} {...base} pendingEmail="a@b.co" />,
  );
  expect(html).toContain("6-digit code sent to a@b.co");
  expect(html).toContain('autoComplete="one-time-code"');
  expect(html).not.toContain('type="password"');
  expect(html).not.toContain("Continue with");
});

test("sign-up asks for consent with an unticked required box; provider buttons carry the same notice", () => {
  const register = renderToStaticMarkup(<AuthFormView mode="register" providers={{ github: false, google: true }} {...base} />);
  expect(register).toMatch(/<input type="checkbox" required="" name="consent"\/>/);
  expect(register).toContain("I am 18+ and agree to the");
  expect(register).toContain("Continuing with Google confirms you are 18+");
  const login = renderToStaticMarkup(<AuthFormView mode="login" providers={{ github: false, google: false }} {...base} />);
  expect(login).not.toContain('type="checkbox"');
  expect(login).toContain('href="/privacy"');
  expect(login).toContain('href="/terms"');
});

test("login offers Forgot password; the reset steps replace the credentials", () => {
  const p = { github: false, google: false };
  const login = renderToStaticMarkup(<AuthFormView mode="login" providers={p} {...base} onForgot={() => {}} />);
  expect(login).toContain("Forgot password?");
  const register = renderToStaticMarkup(<AuthFormView mode="register" providers={p} {...base} onForgot={() => {}} />);
  expect(register).not.toContain("Forgot password?");
  const ask = renderToStaticMarkup(<AuthFormView mode="login" providers={p} {...base} resetStage="ask" />);
  expect(ask).toContain("Send code");
  expect(ask).not.toContain('type="password"');
  const code = renderToStaticMarkup(<AuthFormView mode="login" providers={p} {...base} resetStage="code" />);
  expect(code).toContain('autoComplete="one-time-code"');
  expect(code).toContain("New password");
  expect(code).toContain("Reset password");
  expect(code).toContain("Send a new code");
  expect(code).toContain('aria-label="Show password"');
  expect(code).toContain("At least 10 characters.");
  expect(ask).not.toContain("Send a new code");
});

test("the register password rule sits behind a help mark, not in the page flow", () => {
  const html = renderToStaticMarkup(<AuthFormView mode="register" providers={{ github: false, google: false }} next="/" errors={[]} />);
  expect(html).toMatch(/role="tooltip"[^>]*>At least 10 characters\./);
  expect(html).not.toContain("<small");
});
