import type { IconName } from "./Sprite";

/** Decorative: the control around it carries the accessible name. */
export default function Icon({ name }: { name: IconName }) {
  return (
    <svg className="icon" aria-hidden="true">
      <use href={`#i-${name}`} />
    </svg>
  );
}
