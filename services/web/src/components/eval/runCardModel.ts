import type { RunDetail, RunStatus, TriggerResult } from "../../api/evalTypes";
import { DASH, metric3, ms, seconds1 } from "../../lib/format";
import { shortId } from "../../lib/shortId";
import { formatRelative, formatUtc } from "../../lib/time";

// Every S2 run-card rule (design §4.1, §4.2; eval-ui-run-control A8, A9). Pure, so it is tested
// without the DOM; RunCard only lays the result out.

const HEADLINE_K = "5";

export type StepIcon = "check" | "clock" | "spinner" | "half" | "cross" | null;

export interface StepModel {
  label: string;
  /** done: muted with a check. current: info with aria-current. todo: not reached yet.
   *  muted: an INCOMPLETE / FAILED run's steps, no check. success / error: the outcome step. */
  state: "done" | "current" | "todo" | "muted" | "success" | "error";
  icon: StepIcon;
}

export interface MetricCell {
  label: string;
  value: string;
}

export interface RunCardModel {
  heading: string;
  steps: StepModel[];
  /** The line under the stepper; null when there is nothing to say. */
  detail: { text: string; tone: "muted" | "error" } | null;
  progress: { value: number; max: number; valueText: string } | null;
  /** True for QUEUED: the card shows Cancel. */
  cancellable: boolean;
  /** Info notes with an icon (stale scores, no scores, old golden set). */
  notes: string[];
  /** Muted line after an INCOMPLETE reason. */
  hint: string | null;
  metrics: { headline: MetricCell[]; secondary: MetricCell[] } | null;
  counts: string | null;
  operational: { text: string; alreadyIndexed: boolean } | null;
  identity: string;
  details: MetricCell[];
}

const WORD: Record<RunStatus, string> = {
  QUEUED: "Queued",
  PREPARING: "Preparing",
  COLLECTING: "Collecting",
  SCORING: "Scoring",
  COMPLETE: "Complete",
  INCOMPLETE: "Incomplete",
  FAILED: "Failed",
};

const PHASES: RunStatus[] = ["QUEUED", "PREPARING", "COLLECTING", "SCORING"];

const WAITING: Partial<Record<RunStatus, string>> = {
  PREPARING: "Uploading the eval corpus and waiting for the index…",
  COLLECTING: "Asking the golden questions…",
  SCORING: "Scoring retrieved chunks…",
};

const STALE_NOTE = "Scored with an older scorer version. Metrics are hidden until this run is scored again.";
const NO_SCORES_NOTE = "This run has no scores yet. Metrics show once it is scored.";
const INCOMPLETE_HINT = "Incomplete runs are not scored and can't be compared.";

const short = (v: string | null) => (v ? shortId(v) : DASH);
const runLabel = (id: number | null) => (id === null ? DASH : String(id));

function steps(status: RunStatus): StepModel[] {
  if (status === "INCOMPLETE" || status === "FAILED") {
    const muted = PHASES.map((p): StepModel => ({ label: WORD[p], state: "muted", icon: null }));
    return [...muted, { label: WORD[status], state: "error", icon: status === "INCOMPLETE" ? "half" : "cross" }];
  }
  if (status === "COMPLETE") {
    const done = PHASES.map((p): StepModel => ({ label: WORD[p], state: "done", icon: "check" }));
    return [...done, { label: WORD.COMPLETE, state: "success", icon: "check" }];
  }
  const at = PHASES.indexOf(status);
  const phase = PHASES.map((p, i): StepModel => {
    if (i < at) {
      return { label: WORD[p], state: "done", icon: "check" };
    }
    if (i === at) {
      return { label: WORD[p], state: "current", icon: p === "QUEUED" ? "clock" : "spinner" };
    }
    return { label: WORD[p], state: "todo", icon: null };
  });
  return [...phase, { label: WORD.COMPLETE, state: "todo", icon: null }];
}

function metricsOf(run: RunDetail): RunCardModel["metrics"] {
  const m = run.metrics;
  if (m === null) {
    return null;
  }
  const headline: MetricCell[] = [];
  if (HEADLINE_K in m.recallAt) {
    headline.push({ label: `Recall@${HEADLINE_K}`, value: metric3(m.recallAt[HEADLINE_K]) });
  }
  headline.push({ label: "MRR", value: metric3(m.mrr) });
  // Only the ks the run scored (design §4.1), in numeric order.
  const secondary: MetricCell[] = Object.keys(m.recallAt)
    .filter((k) => k !== HEADLINE_K)
    .sort((a, b) => Number(a) - Number(b))
    .map((k) => ({ label: `Recall@${k}`, value: metric3(m.recallAt[k]) }));
  if (HEADLINE_K in m.meanCoverageAt) {
    secondary.push({ label: `Coverage@${HEADLINE_K}`, value: metric3(m.meanCoverageAt[HEADLINE_K]) });
  }
  return { headline, secondary };
}

const count = (v: number | null) => (v === null ? DASH : String(v));

export function toRunCard(run: RunDetail, currentGoldenVersion: string | null, now: number): RunCardModel {
  const { status } = run;
  const scored = status === "COMPLETE" && run.metricsStatus === "current" && run.metrics !== null;
  const m = scored ? run.metrics : null;

  let detail: RunCardModel["detail"] = null;
  let progress: RunCardModel["progress"] = null;
  const notes: string[] = [];

  if (status === "QUEUED") {
    const position = run.queuePosition === null ? "" : `, position ${run.queuePosition}`;
    detail = { text: `Queued${position}.`, tone: "muted" };
  } else if (status === "PREPARING" && run.progress && run.progress.total > 0) {
    const { indexed, total } = run.progress;
    detail = { text: `Indexing ${indexed} of ${total} documents`, tone: "muted" };
    progress = { value: indexed, max: total, valueText: `${indexed} of ${total} documents indexed` };
  } else if (WAITING[status]) {
    detail = { text: WAITING[status] ?? "", tone: "muted" };
  } else if (status === "COMPLETE") {
    if (scored) {
      const finished = run.finishedAt === null ? Number.NaN : Date.parse(run.finishedAt);
      detail = Number.isFinite(finished) ? { text: `Finished ${formatRelative(now - finished)}`, tone: "muted" } : null;
    } else {
      notes.push(run.metricsStatus === "stale" ? STALE_NOTE : NO_SCORES_NOTE);
    }
    const g = run.goldenVersion;
    if (g !== null && currentGoldenVersion !== null && g !== currentGoldenVersion) {
      notes.push(
        `This run used golden set ${shortId(g)}; the current set is ${shortId(currentGoldenVersion)}. Run again to compare it with new runs.`,
      );
    }
  } else if (run.failureReason) {
    detail = { text: run.failureReason, tone: status === "FAILED" ? "error" : "muted" };
  }

  return {
    heading: `Run #${runLabel(run.id)} · ${WORD[status]}`,
    steps: steps(status),
    detail,
    progress,
    cancellable: status === "QUEUED",
    notes,
    hint: status === "INCOMPLETE" ? INCOMPLETE_HINT : null,
    metrics: scored ? metricsOf(run) : null,
    counts: m
      ? [
          `${count(m.scored)} scored`,
          `${count(m.excluded)} excluded (unanswerable)`,
          `${count(m.errored)} errored`,
          ...(m.timeouts ? [`${m.timeouts} timed out`] : []),
        ].join(" · ")
      : null,
    operational: m
      ? {
          text: `Latency p50 ${ms(m.latencyP50Ms)} · p95 ${ms(m.latencyP95Ms)} · Index ${seconds1(m.timeToIndexS)}`,
          alreadyIndexed: m.timeToIndexS === null,
        }
      : null,
    identity: `Golden ${short(run.goldenVersion)} · corpus ${short(run.corpusHash)} · k ${run.k ?? DASH} · analytics ${short(run.analyticsSha)}`,
    details: [
      { label: "Fingerprint", value: run.fingerprint ?? DASH },
      { label: "Corpus hash", value: run.corpusHash ?? DASH },
      { label: "Analytics sha", value: run.analyticsSha ?? DASH },
      { label: "Scorer version", value: run.scorerVersion ?? DASH },
      { label: "Created", value: formatUtc(run.createdAt) },
      { label: "Started", value: formatUtc(run.preparingStartedAt) },
      { label: "Indexed", value: formatUtc(run.allIndexedAt) },
      { label: "Finished", value: formatUtc(run.finishedAt) },
    ],
  };
}

export interface SeenRun {
  id: number | null;
  status: RunStatus;
}

/**
 * What the LiveRegion says when a poll sees the shown run change status (spec A9). Null on first
 * load, for another run, or when only the queue position moved.
 */
export function statusAnnouncement(prev: SeenRun | null, run: RunDetail): string | null {
  if (prev === null || prev.id !== run.id || prev.status === run.status) {
    return null;
  }
  const name = `Run ${runLabel(run.id)}`;
  const reason = run.failureReason ? `: ${run.failureReason}` : "";
  switch (run.status) {
    case "COMPLETE": {
      const r5 = run.metricsStatus === "current" ? run.metrics?.recallAt[HEADLINE_K] : undefined;
      return r5 === undefined ? `${name} completed` : `${name} completed: Recall@${HEADLINE_K} ${metric3(r5)}`;
    }
    case "INCOMPLETE":
      return `${name} is incomplete${reason}`;
    case "FAILED":
      return `${name} failed${reason}`;
    default:
      return `${name} is ${WORD[run.status].toLowerCase()}`;
  }
}

/** The run a trigger returned, shown before GET /runs/<id> answers (plan PD6). */
export function seedDetail(t: TriggerResult): RunDetail {
  const { created: _created, ...run } = t;
  return { ...run, scorerVersion: null, metricsStatus: "none", metrics: null };
}
