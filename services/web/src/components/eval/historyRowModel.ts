import { isTerminal, type ActiveRun, type RunDetail, type RunListItem, type TriggerResult } from "../../api/evalTypes";
import { metric3 } from "../../lib/format";
import { formatRelative } from "../../lib/time";
import type { EvalBadgeStatus, DocumentBadgeStatus } from "../ui/StatusBadge";

// S2 history rules (design §4.1; eval-ui-run-control A5, A7, PD9). Pure, so they are tested
// without the DOM.

const HEADLINE_K = "5";

export interface HistoryRowModel {
  id: number | null;
  /** "#7" */
  label: string;
  badge: { status: EvalBadgeStatus | DocumentBadgeStatus; label?: string };
  time: string | null;
  /** "R@5 0.857  MRR 0.617" for COMPLETE runs with current scores. */
  metricsText: string | null;
  /** The failure reason for INCOMPLETE and FAILED runs, shown on one line. */
  reasonText: string | null;
  shown: boolean;
  accessibleName: string;
}

function badgeAndWord(run: RunListItem): { badge: HistoryRowModel["badge"]; word: string } {
  switch (run.status) {
    case "QUEUED": {
      const p = run.queuePosition;
      return {
        badge: { status: "run-queued", label: p === null ? "Queued" : `Queued #${p}` },
        word: p === null ? "queued" : `queued, position ${p}`,
      };
    }
    case "COMPLETE":
      return { badge: { status: "complete" }, word: "complete" };
    case "INCOMPLETE":
      return { badge: { status: "incomplete" }, word: "incomplete" };
    case "FAILED":
      return { badge: { status: "failed" }, word: "failed" };
    default:
      return { badge: { status: "running" }, word: `running: ${run.status.toLowerCase()}` };
  }
}

export function toHistoryRow(run: RunListItem, shownId: number | null, now: number): HistoryRowModel {
  const { badge, word } = badgeAndWord(run);
  const at = isTerminal(run.status) ? run.finishedAt : run.createdAt;
  const t = at === null ? Number.NaN : Date.parse(at);
  const time = Number.isFinite(t) ? formatRelative(now - t) : null;

  const h = run.status === "COMPLETE" ? run.headlineMetrics : null;
  const r5 = h ? metric3(h.recallAt[HEADLINE_K]) : null;
  const mrr = h ? metric3(h.mrr) : null;
  const failed = run.status === "INCOMPLETE" || run.status === "FAILED";
  const reasonText = failed ? run.failureReason : null;
  const shown = run.id !== null && run.id === shownId;

  const parts = [
    `Run ${run.id ?? "—"}`,
    word,
    time,
    h ? `Recall@${HEADLINE_K} ${r5}, MRR ${mrr}` : null,
    reasonText,
    shown ? "shown" : null,
  ];
  return {
    id: run.id,
    label: `#${run.id ?? "—"}`,
    badge,
    time,
    metricsText: h ? `R@${HEADLINE_K} ${r5}  MRR ${mrr}` : null,
    reasonText,
    shown,
    accessibleName: parts.filter((p): p is string => p !== null && p !== "").join(", "),
  };
}

/** The polled shown run is fresher than the last history fetch (spec A3). */
export function withShownRun(items: RunListItem[], shown: RunDetail | undefined): RunListItem[] {
  if (!shown || !items.some((r) => r.id === shown.id)) {
    return items;
  }
  return items.map((r) =>
    r.id === shown.id
      ? {
          ...r,
          status: shown.status,
          queuePosition: shown.queuePosition,
          progress: shown.progress,
          failureReason: shown.failureReason,
          finishedAt: shown.finishedAt,
        }
      : r,
  );
}

/** A just-triggered run, first in the list until the history refetch lists it (plan PD6). */
export function withSeed(items: RunListItem[], seed: TriggerResult | null): RunListItem[] {
  if (seed === null || items.some((r) => r.id === seed.id)) {
    return items;
  }
  const { created: _created, ...run } = seed;
  return [{ ...run, headlineMetrics: null }, ...items];
}

/**
 * The run that disables Run evaluation (design §4.3): this recipe's first queued or active run in
 * history, else S1's active run for it (fresher for runs started elsewhere, spec D2).
 */
export function blockingRun(items: RunListItem[], activeRun: ActiveRun | null): { id: number; queued: boolean } | null {
  const own = items.find((r) => r.id !== null && !isTerminal(r.status));
  if (own && own.id !== null) {
    return { id: own.id, queued: own.status === "QUEUED" };
  }
  if (activeRun && activeRun.id !== null) {
    return { id: activeRun.id, queued: activeRun.status === "QUEUED" };
  }
  return null;
}
