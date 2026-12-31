import { Button } from "../ui/Button";
import { ErrorIcon, InfoIcon } from "../ui/icons";
import { ProgressBar } from "../ui/ProgressBar";
import { MetricsGrid } from "./MetricsGrid";
import { RunDetails } from "./RunDetails";
import { RunStepper } from "./RunStepper";
import type { RunCardModel } from "./runCardModel";
import styles from "./RunCard.module.css";

interface Props {
  card: RunCardModel;
  /** Shown for a QUEUED run only (design §4.3). */
  onCancel?: () => void;
  cancelling?: boolean;
}

/** The S2 run card (design §4.1, §4.2). All text comes from toRunCard. */
export function RunCard({ card, onCancel, cancelling = false }: Props) {
  return (
    <section className={styles.card} aria-labelledby="run-card-title">
      <h3 id="run-card-title" className={styles.heading}>
        {card.heading}
      </h3>
      <RunStepper steps={card.steps} />
      {card.detail && (
        <p className={`${styles.detail} ${card.detail.tone === "error" ? styles.error : ""}`}>
          {card.detail.tone === "error" && <ErrorIcon />}
          <span>{card.detail.text}</span>
          {card.cancellable && onCancel && (
            <Button variant="ghost" busy={cancelling} disabled={cancelling} onClick={onCancel}>
              Cancel
            </Button>
          )}
        </p>
      )}
      {card.progress && (
        <ProgressBar value={card.progress.value} max={card.progress.max} label="Indexing progress" valueText={card.progress.valueText} />
      )}
      {card.hint && <p className={styles.muted}>{card.hint}</p>}
      {card.notes.map((n) => (
        <p key={n} className={styles.note}>
          <InfoIcon />
          <span>{n}</span>
        </p>
      ))}
      {card.metrics && <MetricsGrid metrics={card.metrics} />}
      {card.counts && <p className={styles.line}>{card.counts}</p>}
      {card.operational && (
        <p className={styles.line}>
          {card.operational.text}
          {card.operational.alreadyIndexed && <span className={styles.muted}> (already indexed)</span>}
        </p>
      )}
      <div className={styles.identity}>
        <span className={styles.identityText}>{card.identity}</span>
        <RunDetails rows={card.details} />
      </div>
    </section>
  );
}
