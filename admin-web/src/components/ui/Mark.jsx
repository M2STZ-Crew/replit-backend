/* The small signs the design types as letters (← → ✓ ✕ ☰), drawn. The console's
 * Inter holds the Latin alphabet only, so each computer filled these in from a
 * font of its own, never the design's. One is as tall as the text beside it
 * and takes its colour, and is decorative, like the character it stands for. */
const SIGNS = {
  arrow: ['M2.6 8h10.4M8.4 3.8 12.8 8l-4.4 4.2', 1.7],
  back: ['M13.4 8h-10M8.2 3.2 3.4 8l4.8 4.8', 2],
  check: ['M2.8 8.3l3.4 3.2 7-6.9', 1.9],
  close: ['M2.9 2.9l10.2 10.2M13.1 2.9 2.9 13.1', 1.25],
  menu: ['M2.5 4h11M2.5 8h11M2.5 12h11', 1.6],
  slash: ['M4 12l8-8', 1.7],
};

export default function Mark({ name }) {
  const [path, stroke] = SIGNS[name];
  return (
    <svg
      className="rpl-mark"
      viewBox="0 0 16 16"
      fill="none"
      stroke="currentColor"
      strokeWidth={stroke}
      aria-hidden="true"
      focusable="false"
    >
      <path d={path} />
    </svg>
  );
}
