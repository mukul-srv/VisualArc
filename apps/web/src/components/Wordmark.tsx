export default function Wordmark({ size = "header" }: { size?: "menu" | "header" | "footer" }) {
  return (
    <svg className="wordmark" data-size={size} role="img" aria-label="Edifeye">
      <use href="#edifeye" />
    </svg>
  );
}
