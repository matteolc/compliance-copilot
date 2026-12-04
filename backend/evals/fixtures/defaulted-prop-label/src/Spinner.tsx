import styles from "./spinner.module.css";

/**
 * Decorative only: the surrounding loading region carries the accessible
 * label. Animates on the compositor thread instead of SVG SMIL.
 */
export function Spinner({ size = "md" }: { size?: "sm" | "md" | "xl" }) {
  return <span aria-hidden="true" className={`${styles.spinner} ${size}`} />;
}
