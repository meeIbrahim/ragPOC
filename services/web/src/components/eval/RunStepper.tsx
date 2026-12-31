import type { ReactNode } from "react";
import { CheckIcon, ClockIcon, CrossIcon, HalfCircleIcon, SpinnerIcon } from "../ui/icons";
import type { StepIcon, StepModel } from "./runCardModel";
import styles from "./RunStepper.module.css";

const ICONS: Record<Exclude<StepIcon, null>, ReactNode> = {
  check: <CheckIcon />,
  clock: <ClockIcon />,
  spinner: <SpinnerIcon />,
  half: <HalfCircleIcon />,
  cross: <CrossIcon />,
};

/** The run's five steps (design §4.1, §7): an ordered list, the current step marked for AT. */
export function RunStepper({ steps }: { steps: StepModel[] }) {
  return (
    <ol className={styles.steps} aria-label="Run progress">
      {steps.map((s, i) => (
        <li key={s.label} className={`${styles.step} ${styles[s.state] ?? ""}`} aria-current={s.state === "current" ? "step" : undefined}>
          {s.icon ? ICONS[s.icon] : s.state === "todo" && i < steps.length - 1 ? <span className={styles.number}>{i + 1}</span> : null}
          {s.label}
        </li>
      ))}
    </ol>
  );
}
