import { CheckIcon, CrossIcon, DashIcon, ErrorIcon } from "../ui/icons";
import type { OutcomeKind } from "./questionModel";
import styles from "./OutcomeIcon.module.css";

// Outcome icon and tone (design §4.4; eval-ui-questions A3, PD12). Always shown next to its word.
const ICONS = { hit: CheckIcon, miss: CrossIcon, error: ErrorIcon, excluded: DashIcon, notScored: DashIcon };

export function OutcomeIcon({ kind }: { kind: OutcomeKind }) {
  const Icon = ICONS[kind];
  return (
    <span className={`${styles.icon} ${styles[kind]}`}>
      <Icon />
    </span>
  );
}
