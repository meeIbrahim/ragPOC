import type { ReactNode } from "react";
import { CheckIcon, ClockIcon, CrossIcon, DotIcon, HalfCircleIcon, InfoIcon, RingIcon, SpinnerIcon } from "./icons";
import styles from "./StatusBadge.module.css";

export type DocumentBadgeStatus = "queued" | "uploading" | "processing" | "indexed" | "failed";

// Evaluation kinds (eval-ui-recipes A2). No amber in any badge (design §3.2).
export type EvalBadgeStatus =
  | "reachable"
  | "unreachable"
  | "not-configured"
  | "run-queued"
  | "running"
  | "golden-old"
  // Run outcomes (eval-ui-run-control PD18); a FAILED run uses the document "failed" kind.
  | "complete"
  | "incomplete";

export type BadgeStatus = DocumentBadgeStatus | EvalBadgeStatus;

const look: Record<BadgeStatus, { label: string; icon: ReactNode; tone: string }> = {
  queued: { label: "Queued", icon: <ClockIcon />, tone: "queued" },
  uploading: { label: "Uploading", icon: <SpinnerIcon />, tone: "info" },
  processing: { label: "Processing", icon: <SpinnerIcon />, tone: "info" },
  indexed: { label: "Indexed", icon: <CheckIcon />, tone: "success" },
  failed: { label: "Failed", icon: <CrossIcon />, tone: "error" },
  reachable: { label: "Reachable", icon: <DotIcon />, tone: "success" },
  unreachable: { label: "Unreachable", icon: <CrossIcon />, tone: "error" },
  "not-configured": { label: "Not configured", icon: <RingIcon />, tone: "neutral" },
  "run-queued": { label: "Queued", icon: <ClockIcon />, tone: "info" },
  running: { label: "Running", icon: <SpinnerIcon />, tone: "info" },
  "golden-old": { label: "Golden · old", icon: <InfoIcon />, tone: "info" },
  complete: { label: "Complete", icon: <CheckIcon />, tone: "success" },
  incomplete: { label: "Incomplete", icon: <HalfCircleIcon />, tone: "error" },
};

/**
 * Icon plus text plus color: status is never shown by color alone (tokens.md). `label` replaces
 * the default text for kinds that carry a value ("Queued #2", "Golden v0 · old").
 */
export function StatusBadge({ status, label }: { status: BadgeStatus; label?: string }) {
  const { label: fallback, icon, tone } = look[status];
  return (
    <span className={`${styles.badge} ${styles[tone] ?? ""}`}>
      {icon}
      {label ?? fallback}
    </span>
  );
}
