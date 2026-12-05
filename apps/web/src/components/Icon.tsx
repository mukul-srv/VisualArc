import type { IconName } from "./Sprite";

/** Decorative: the control around it carries the accessible name. */
export default function Icon({ name, className }: { name: IconName; className?: string }) {
  return (
    <svg className={className ? `icon ${className}` : "icon"} aria-hidden="true">
      <use href={`#i-${name}`} />
    </svg>
  );
}
