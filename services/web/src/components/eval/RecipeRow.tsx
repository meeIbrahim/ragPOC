import { StatusBadge } from "../ui/StatusBadge";
import type { RecipeRowModel } from "./recipeRowModel";
import styles from "./RecipeRow.module.css";

interface Props {
  id: string;
  row: RecipeRowModel;
  selected: boolean;
  active: boolean;
  onActivate: () => void;
}

/** One S1 row (design §3.1): name and reachability, fingerprint and run, headline metrics. */
export function RecipeRow({ id, row, selected, active, onActivate }: Props) {
  const classes = [styles.row, selected && styles.selected, active && styles.active].filter(Boolean).join(" ");
  return (
    <li id={id} role="option" aria-label={row.accessibleName} aria-selected={selected} className={classes} onClick={onActivate}>
      <span className={styles.line}>
        <span className={styles.name} dir="auto">
          {row.name}
        </span>
        {row.reachability && (
          <span className={styles.trailing}>
            <StatusBadge status={row.reachability} />
          </span>
        )}
      </span>
      <span className={styles.line}>
        <span className={styles.meta}>
          {row.fingerprintShort} · {row.runText}
        </span>
        {row.activity && (
          <span className={styles.trailing}>
            <StatusBadge status={row.activity.status} label={row.activity.label} />
          </span>
        )}
      </span>
      {(row.metrics || row.staleText) && (
        <span className={styles.line}>
          {row.metrics ? (
            <span className={styles.metrics}>
              R@5 {row.metrics.recall5}
              <span className={styles.gap}>MRR {row.metrics.mrr}</span>
            </span>
          ) : (
            <span className={styles.stale}>{row.staleText}</span>
          )}
          {row.goldenOld && (
            <span className={styles.trailing}>
              <StatusBadge status="golden-old" label={row.goldenOld} />
            </span>
          )}
        </span>
      )}
    </li>
  );
}
