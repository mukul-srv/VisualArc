import styles from "./plan-loader.module.css";

// The mark, set out like a drawing: guides and points, arcs, outline, faces, then the finished logo.
// Coordinates match #edifeye-mark in Sprite.tsx.
const GUIDES = ["M91 625V915", "M196 625V915", "M281 625V915", "M60 668H355", "M60 857H355", "M70 723L300 619", "M80 864L225 814", "M180 830L345 858"];
const ARCS = ["M208 637A135 135 0 1 1 207.9 637", "M232 649A93 93 0 0 1 281 834", "M91 713Q150 640 281 668"];
const OUTLINE = ["M91 713L232 649L281 668L109 743V860L91 857Z", "M281 668V834", "M127 736L196 762V832", "M166 751V841", "M110 862L197 832L325 852L223 895Z"];
const POINTS = [[91, 713], [232, 649], [91, 857], [196, 832], [325, 852]];

export function BuildMark() {
  return (
    <svg className={styles.build} viewBox="50 614 316 316" aria-hidden="true">
      <g className={styles.guides}>{GUIDES.map((d) => <path key={d} d={d} pathLength={1} />)}</g>
      <g className={styles.arcs}>{ARCS.map((d) => <path key={d} d={d} pathLength={1} />)}</g>
      <g className={styles.points}>{POINTS.map(([x, y]) => <circle key={`${x} ${y}`} cx={x} cy={y} r="3.5" />)}</g>
      <g className={styles.faces}>
        <path d={OUTLINE[0]} />
        <path d="M166 751L196 762V832L166 841Z" />
        <path d={OUTLINE[4]} />
      </g>
      <g className={styles.outline}>{OUTLINE.map((d) => <path key={d} d={d} pathLength={1} />)}</g>
      <use className={styles.final} href="#edifeye-mark" x="81" y="645" width="254" height="254" />
    </svg>
  );
}

export default function PlanLoader({ label = "Loading" }: { label?: string }) {
  return (
    <div className={styles.wrap} role="status" aria-live="polite">
      <BuildMark />
      <span className={styles.label}>{label}</span>
    </div>
  );
}
