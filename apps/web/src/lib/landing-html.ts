const ACCOUNT = '<p><a href="/app">Open workspace</a> · <a href="/login">Log in</a> · <a href="/register">Create account</a></p>';

/** Cut the head-auth anchor (and the space before it) by scanning, not a backtracking regex. */
function withoutHeadAuth(html: string): string {
  const at = html.indexOf("head-auth");
  const start = at < 0 ? -1 : html.lastIndexOf("<a ", at);
  const open = at < 0 ? -1 : html.indexOf(">", at);
  const end = open < 0 ? -1 : html.indexOf("</a>", open);
  if (start < 0 || end < 0 || html.slice(start, at).includes(">") || html.slice(open + 1, end).includes("<")) return html;
  return html.slice(0, start).trimEnd() + html.slice(end + 4);
}

/** The static demo host has no API, so it gets no account control and no account links. */
export function landingHtml(html: string, demoOnly: boolean): string {
  return demoOnly
    ? withoutHeadAuth(html)
    : html.replace(/(<nav class="b" aria-label="Sheet index">[\s\S]*?)<\/nav>/, `$1${ACCOUNT}</nav>`);
}
