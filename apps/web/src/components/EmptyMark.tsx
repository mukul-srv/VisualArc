/** Line drawing for an empty list; the text beside it carries the meaning. */
export default function EmptyMark() {
  return (
    <svg width="96" height="72" viewBox="0 0 96 72" aria-hidden="true" fill="none" stroke="var(--ink-2)" strokeWidth="1.5" strokeLinecap="round">
      <svg x="26" y="0" width="44" height="44" viewBox="0 0 32 32">
        <use href="#edifeye-mark" />
      </svg>
      <path d="M12 60H84M12 54v12M84 54v12M8 64l8-8M80 64l8-8" />
    </svg>
  );
}
