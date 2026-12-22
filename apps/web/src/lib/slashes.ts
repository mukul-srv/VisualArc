/** Drop trailing slashes; a loop, because a `/\/+$/` regex backtracks quadratically on long runs. */
export function trimTrailingSlashes(s: string): string {
  let end = s.length;
  while (end > 0 && s[end - 1] === "/") end--;
  return s.slice(0, end);
}
