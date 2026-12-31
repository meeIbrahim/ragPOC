import { useId, useState } from "react";
import { Button } from "../ui/Button";
import { ChevronIcon } from "../ui/icons";
import type { MetricCell } from "./runCardModel";
import styles from "./RunDetails.module.css";

/**
 * "Run details ▸" disclosure (design §4.1, §7): full hashes and absolute UTC times as visible text,
 * not tooltips. Collapsed per run: RunCard is keyed by run id (plan PD17).
 */
export function RunDetails({ rows }: { rows: MetricCell[] }) {
  const [open, setOpen] = useState(false);
  const id = useId();
  return (
    <>
      <Button variant="ghost" aria-expanded={open} aria-controls={id} onClick={() => setOpen((o) => !o)} className={styles.toggle}>
        Run details
        <ChevronIcon open={open} />
      </Button>
      <dl id={id} hidden={!open} className={styles.list}>
        {rows.map((r) => (
          <div key={r.label} className={styles.row}>
            <dt className={styles.label}>{r.label}</dt>
            <dd className={styles.value}>{r.value}</dd>
          </div>
        ))}
      </dl>
    </>
  );
}
