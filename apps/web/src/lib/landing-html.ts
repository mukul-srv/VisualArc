const ACCOUNT = '<p><a href="/app">Open workspace</a> · <a href="/login">Log in</a> · <a href="/register">Create account</a></p>';

/** The static demo host has no API, so it gets no account control and no account links. */
export function landingHtml(html: string, demoOnly: boolean): string {
  return demoOnly
    ? html.replace(/\s*<a [^>]*head-auth[^>]*>[^<]*<\/a>/, "")
    : html.replace(/(<nav class="b" aria-label="Sheet index">[\s\S]*?)<\/nav>/, `$1${ACCOUNT}</nav>`);
}
