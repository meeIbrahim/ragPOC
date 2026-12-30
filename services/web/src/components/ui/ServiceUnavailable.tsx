import { Button } from "./Button";
import { ErrorIcon } from "./icons";
import styles from "./ServiceUnavailable.module.css";

/** The first-load 503 card (design §3.3). Polling recovers on its own; Try again refetches now. */
export function ServiceUnavailable({ onRetry, retrying = false }: { onRetry: () => void; retrying?: boolean }) {
  return (
    <div className={styles.card}>
      <p className={styles.title}>
        <ErrorIcon />
        <span>Evaluation service unavailable</span>
      </p>
      <p className={styles.body}>Center can't reach analytics. The Ask tab still works.</p>
      <Button variant="secondary" busy={retrying} onClick={onRetry}>
        Try again
      </Button>
    </div>
  );
}
