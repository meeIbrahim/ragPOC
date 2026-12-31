import styles from "./ProgressBar.module.css";

interface Props {
  value: number;
  max: number;
  /** Accessible name. */
  label: string;
  /** Spoken value, e.g. "9 of 14 documents indexed" (design §9). */
  valueText: string;
}

/** Determinate 4px bar (design §7): info on border, width transition on change (design §8). */
export function ProgressBar({ value, max, label, valueText }: Props) {
  const pct = max > 0 ? Math.min(100, Math.max(0, (value / max) * 100)) : 0;
  return (
    <div
      role="progressbar"
      aria-label={label}
      aria-valuemin={0}
      aria-valuemax={max}
      aria-valuenow={value}
      aria-valuetext={valueText}
      className={styles.track}
    >
      <div className={styles.fill} style={{ width: `${pct}%` }} />
    </div>
  );
}
