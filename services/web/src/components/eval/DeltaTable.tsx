import { Skeleton } from "../ui/Skeleton";
import type { DeltaRow } from "./compareModel";
import styles from "./DeltaTable.module.css";

/** Recall@1/3/5/10, MRR, coverage, two latencies, time to index (design §6.2, eval-ui-compare A7). */
export const DELTA_SKELETON_ROWS = 9;

interface Props {
  /** Null while the compare loads: the skeleton. */
  rows: DeltaRow[] | null;
  footnotes: string[];
}

/** Signed B − A deltas with no color: "better" differs per row (design §6.1). */
export function DeltaTable({ rows, footnotes }: Props) {
  if (rows === null) {
    return (
      <div className={styles.loading} data-testid="deltas-loading">
        {Array.from({ length: DELTA_SKELETON_ROWS }, (_, i) => (
          <Skeleton key={i} />
        ))}
      </div>
    );
  }
  return (
    <div className={styles.wrap}>
      <table className={styles.table} aria-label="Metrics">
        <thead>
          <tr>
            <th scope="col">Metric</th>
            <th scope="col" className={styles.num}>
              A
            </th>
            <th scope="col" className={styles.num}>
              B
            </th>
            <th scope="col" className={styles.num}>
              B {"\u2212"} A
            </th>
          </tr>
        </thead>
        <tbody>
          {rows.map((r) => (
            <tr key={r.key}>
              <th scope="row">{r.label}</th>
              <td className={styles.num}>{r.a}</td>
              <td className={styles.num}>{r.b}</td>
              <td className={styles.num}>{r.delta}</td>
            </tr>
          ))}
        </tbody>
      </table>
      {footnotes.map((f) => (
        <p key={f} className={styles.footnote}>
          {f}
        </p>
      ))}
    </div>
  );
}
