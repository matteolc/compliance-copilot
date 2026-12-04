import { GLYPHS } from "./glyphs";

export function IconButton({
  icon,
  onClick,
}: {
  icon: keyof typeof GLYPHS;
  onClick: () => void;
}) {
  return (
    <button className="icon-button" onClick={onClick}>
      <svg viewBox="0 0 24 24" className="icon-button__glyph" focusable="false">
        <path d={GLYPHS[icon]} />
      </svg>
    </button>
  );
}
