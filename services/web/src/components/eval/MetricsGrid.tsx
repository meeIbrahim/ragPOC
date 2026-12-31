import type { MetricCell, RunCardModel } from "./runCardModel";
import styles from "./MetricsGrid.module.css";

function Group({ cells, size }: { cells: MetricCell[]; size: "headline" | "secondary" }) {
  return (
    <dl className={styles.group}>
      {cells.map((c) => (
        <div key={c.label} className={styles.cell}>
          <dt className={styles.label}>{c.label}</dt>
          <dd className={`${styles.value} ${styles[size]}`}>{c.value}</dd>
        </div>
      ))}
    </dl>
  );
}

/** Headline (22px) and secondary (16px) metric groups, split by a hairline (design §4.1). */
export function MetricsGrid({ metrics }: { metrics: NonNullable<RunCardModel["metrics"]> }) {
  return (
    <div className={styles.grid} data-testid="metrics-grid">
      <Group cells={metrics.headline} size="headline" />
      {metrics.secondary.length > 0 && (
        <>
          <span className={styles.divider} aria-hidden="true" />
          <Group cells={metrics.secondary} size="secondary" />
        </>
      )}
    </div>
  );
}
