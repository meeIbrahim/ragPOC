import type { ReactNode } from "react";
import styles from "./TwoPanelLayout.module.css";

/** The shared two-column grid: a --size-docs-panel left column and a fluid right one. Panels own their card styles. */
export function TwoPanelLayout({ left, right, className }: { left: ReactNode; right: ReactNode; className?: string }) {
  return (
    <div className={className ? `${styles.layout} ${className}` : styles.layout}>
      {left}
      {right}
    </div>
  );
}
