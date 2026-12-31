import { useId } from "react";
import type { Mcnemar } from "../../api/evalTypes";
import { DEFAULT_HIT_K } from "../../limits";
import { mcnemarLines } from "./compareModel";
import styles from "./McNemarCard.module.css";

interface Props {
  mcnemar: Mcnemar | null;
  absentReason: string | null;
}

/** Exact McNemar at the primary k, `n` always next to `p`, no better/worse wording (eval-ui-compare A8). */
export function McNemarCard({ mcnemar, absentReason }: Props) {
  const titleId = useId();
  const k = mcnemar?.k ?? DEFAULT_HIT_K;
  const { stats, sentence } = mcnemarLines(mcnemar, absentReason);
  return (
    <section className={styles.card} aria-labelledby={titleId}>
      <h3 id={titleId} className={styles.title}>
        Recall@{k} (Hit@{k}) · exact McNemar
      </h3>
      {stats !== null && <p className={styles.stats}>{stats}</p>}
      <p className={styles.sentence}>{sentence}</p>
    </section>
  );
}
