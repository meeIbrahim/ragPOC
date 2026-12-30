import { refreshText, type RefreshReason } from "../../lib/evalErrors";
import { Spinner } from "./Spinner";
import styles from "./RefreshStatus.module.css";

/** The muted line under a panel title when a refresh fails after a good load (design §3.3). */
export function RefreshStatus({ reason }: { reason: RefreshReason }) {
  return (
    <p className={styles.line}>
      <Spinner />
      <span>{refreshText(reason)}</span>
    </p>
  );
}
