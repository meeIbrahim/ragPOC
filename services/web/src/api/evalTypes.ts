// Wire types mirror the analytics JSON (api/app.py, api/views.py, compare.py; snake_case). Domain
// types are camelCase; each has one from… mapper (eval-ui-shell A4, PD10). Mappers never throw: a
// missing scalar becomes null, a missing list [] and a missing map {}. Per-k maps keep the wire's
// string keys ("5"), and timestamps stay ISO UTC strings; formatting is the screens' job.

export type RunStatus = "QUEUED" | "PREPARING" | "COLLECTING" | "SCORING" | "COMPLETE" | "INCOMPLETE" | "FAILED";

export type MetricsStatus = "current" | "stale" | "none";

const RUN_STATUSES: readonly RunStatus[] = [
  "QUEUED",
  "PREPARING",
  "COLLECTING",
  "SCORING",
  "COMPLETE",
  "INCOMPLETE",
  "FAILED",
];

const TERMINAL: readonly RunStatus[] = ["COMPLETE", "INCOMPLETE", "FAILED"];

/** An unknown status (a newer analytics) reads as FAILED, which is terminal, so nothing polls it forever. */
export function toRunStatus(s: unknown): RunStatus {
  return RUN_STATUSES.includes(s as RunStatus) ? (s as RunStatus) : "FAILED";
}

export function isTerminal(status: RunStatus): boolean {
  return TERMINAL.includes(status);
}

function toMetricsStatus(s: unknown): MetricsStatus {
  return s === "current" || s === "stale" ? s : "none";
}

// ---- Wire types ----

type WirePerK<T> = Record<string, T> | null;

export interface WireMetrics {
  scored: number | null;
  errored: number | null;
  timeouts: number | null;
  excluded: number | null;
  recall_at: WirePerK<number>;
  mrr: number | null;
  mean_coverage_at: WirePerK<number>;
  latency_p50_ms: number | null;
  latency_p95_ms: number | null;
  time_to_index_s: number | null;
}

export interface WireActiveRun {
  id: number;
  status: string;
  queue_position: number | null;
}

export interface WireLatestCompleteRun {
  id: number;
  finished_at: string | null;
  fingerprint: string | null;
  golden_version: string | null;
  corpus_hash: string | null;
  k: number | null;
  metrics_status: string;
  metrics: WireMetrics | null;
}

export interface WireRecipe {
  name: string;
  configured: boolean;
  endpoint: string | null;
  reachable: boolean | null;
  fingerprint: string | null;
  probe_error: string | null;
  active_run: WireActiveRun | null;
  latest_complete_run: WireLatestCompleteRun | null;
}

export interface WireRecipes {
  current_golden_version: string | null;
  recipes: WireRecipe[];
}

export interface WireRun {
  id: number;
  recipe: string;
  status: string;
  queue_position: number | null;
  endpoint: string | null;
  fingerprint: string | null;
  golden_version: string | null;
  corpus_hash: string | null;
  analytics_sha: string | null;
  k: number | null;
  failure_reason: string | null;
  progress: { indexed: number; total: number } | null;
  created_at: string | null;
  preparing_started_at: string | null;
  first_xadd_at: string | null;
  all_indexed_at: string | null;
  finished_at: string | null;
}

export interface WireRunListItem extends WireRun {
  headline_metrics: { recall_at: Record<string, number>; mrr: number | null } | null;
}

export interface WireRunList {
  runs: WireRunListItem[];
}

export interface WireRunDetail extends WireRun {
  scorer_version: string | null;
  metrics_status: string;
  metrics: WireMetrics | null;
}

export interface WireTrigger extends WireRun {
  created: boolean;
}

export interface WireContext {
  rank: number | null;
  text: string;
  doc_hash: string | null;
  score: number | null;
  title: string | null;
  matched_spans: [number, number][] | null;
}

export interface WireQuestionScores {
  /** analytics stores int(hit), so the wire carries 0/1 (booleans are accepted too). */
  hit: Record<string, boolean | number>;
  coverage: Record<string, number>;
  rr: number | null;
  first_hit_rank: number | null;
}

export interface WireQuestion {
  id: string;
  question: string | null;
  type: string | null;
  latency_ms: number | null;
  error: string | null;
  excluded: boolean | null;
  contexts: WireContext[] | null;
  scores: WireQuestionScores | null;
}

export interface WireQuestions {
  run_id: number;
  scorer_version: string | null;
  metrics_status: string;
  golden_available: boolean;
  questions: WireQuestion[];
}

export interface WireMetricPair {
  a: number | null;
  b: number | null;
  delta: number | null;
}

export interface WireCompareIdentity {
  id: number;
  recipe: string;
  fingerprint: string | null;
  analytics_sha: string | null;
  finished_at: string | null;
}

export interface WireFlipEntry {
  id: string;
  question: string | null;
  a_first_hit_rank: number | null;
  b_first_hit_rank: number | null;
}

export interface WireFlips {
  a_only_count: number;
  b_only_count: number;
  a_only: WireFlipEntry[];
  b_only: WireFlipEntry[];
}

export interface WireCompare {
  a: WireCompareIdentity;
  b: WireCompareIdentity;
  golden_version: string | null;
  corpus_hash: string | null;
  k: number | null;
  scorer_version: string | null;
  same_fingerprint: boolean;
  n_questions: number | null;
  metrics: {
    recall_at: Record<string, WireMetricPair>;
    mrr: WireMetricPair;
    mean_coverage_at: Record<string, WireMetricPair>;
    latency_p50_ms: WireMetricPair;
    latency_p95_ms: WireMetricPair;
    time_to_index_s: WireMetricPair;
  };
  flips: Record<string, WireFlips>;
  mcnemar: {
    k: number;
    n_questions: number;
    a_only: number;
    b_only: number;
    discordant: number;
    p_value: number;
  } | null;
  mcnemar_absent_reason: string | null;
}

// ---- Domain types ----

export type PerK<T = number> = Record<string, T>;

export interface Metrics {
  scored: number | null;
  errored: number | null;
  timeouts: number | null;
  excluded: number | null;
  recallAt: PerK;
  mrr: number | null;
  meanCoverageAt: PerK;
  latencyP50Ms: number | null;
  latencyP95Ms: number | null;
  timeToIndexS: number | null;
}

export interface ActiveRun {
  id: number | null;
  status: RunStatus;
  queuePosition: number | null;
}

export interface LatestCompleteRun {
  id: number | null;
  finishedAt: string | null;
  fingerprint: string | null;
  goldenVersion: string | null;
  corpusHash: string | null;
  k: number | null;
  metricsStatus: MetricsStatus;
  /** Null unless metricsStatus is "current" (eval-ui-api D3). */
  metrics: Metrics | null;
}

export interface Recipe {
  name: string;
  configured: boolean;
  /** Do not render: a host:port the UI never shows (design §4, eval-ui-api D2). */
  endpoint: string | null;
  /** Null for a recipe that only exists in run history (not configured, so not probed). */
  reachable: boolean | null;
  fingerprint: string | null;
  probeError: string | null;
  activeRun: ActiveRun | null;
  latestCompleteRun: LatestCompleteRun | null;
}

export interface RecipesView {
  currentGoldenVersion: string | null;
  recipes: Recipe[];
}

export interface RunView {
  id: number | null;
  recipe: string;
  status: RunStatus;
  queuePosition: number | null;
  /** Do not render: a host:port the UI never shows (design §4, eval-ui-api D2). */
  endpoint: string | null;
  fingerprint: string | null;
  goldenVersion: string | null;
  corpusHash: string | null;
  analyticsSha: string | null;
  k: number | null;
  failureReason: string | null;
  progress: { indexed: number; total: number } | null;
  createdAt: string | null;
  preparingStartedAt: string | null;
  firstXaddAt: string | null;
  allIndexedAt: string | null;
  finishedAt: string | null;
}

export interface HeadlineMetrics {
  recallAt: PerK;
  mrr: number | null;
}

export interface RunListItem extends RunView {
  headlineMetrics: HeadlineMetrics | null;
}

export interface RunDetail extends RunView {
  scorerVersion: string | null;
  metricsStatus: MetricsStatus;
  metrics: Metrics | null;
}

export interface TriggerResult extends RunView {
  /** False when the recipe already had an active run and that run came back instead. */
  created: boolean;
}

export interface RetrievedContext {
  rank: number | null;
  text: string;
  docHash: string | null;
  score: number | null;
  title: string | null;
  /** [start, end) offsets into text; null when the golden set isn't the run's or the item is unanswerable. */
  matchedSpans: [number, number][] | null;
}

export interface QuestionScores {
  hit: PerK<boolean>;
  coverage: PerK;
  rr: number | null;
  firstHitRank: number | null;
}

export interface QuestionEntry {
  id: string;
  question: string | null;
  type: string | null;
  latencyMs: number | null;
  error: string | null;
  excluded: boolean | null;
  contexts: RetrievedContext[] | null;
  scores: QuestionScores | null;
}

export interface QuestionsView {
  runId: number | null;
  scorerVersion: string | null;
  metricsStatus: MetricsStatus;
  goldenAvailable: boolean;
  questions: QuestionEntry[];
}

export interface MetricPair {
  a: number | null;
  b: number | null;
  delta: number | null;
}

export interface CompareIdentity {
  id: number | null;
  recipe: string;
  fingerprint: string | null;
  analyticsSha: string | null;
  finishedAt: string | null;
}

export interface CompareMetrics {
  recallAt: PerK<MetricPair>;
  mrr: MetricPair;
  meanCoverageAt: PerK<MetricPair>;
  latencyP50Ms: MetricPair;
  latencyP95Ms: MetricPair;
  timeToIndexS: MetricPair;
}

export interface FlipEntry {
  id: string;
  question: string | null;
  aFirstHitRank: number | null;
  bFirstHitRank: number | null;
}

export interface Flips {
  aOnlyCount: number;
  bOnlyCount: number;
  aOnly: FlipEntry[];
  bOnly: FlipEntry[];
}

export interface Mcnemar {
  k: number | null;
  nQuestions: number | null;
  aOnly: number | null;
  bOnly: number | null;
  discordant: number | null;
  pValue: number | null;
}

export interface CompareView {
  a: CompareIdentity;
  b: CompareIdentity;
  goldenVersion: string | null;
  corpusHash: string | null;
  k: number | null;
  scorerVersion: string | null;
  sameFingerprint: boolean;
  nQuestions: number | null;
  metrics: CompareMetrics;
  flips: PerK<Flips>;
  mcnemar: Mcnemar | null;
  mcnemarAbsentReason: string | null;
}

// ---- Mappers ----

function orNull<T>(v: T | null | undefined): T | null {
  return v ?? null;
}

function mapValues<A, B>(m: Record<string, A> | null | undefined, f: (a: A) => B): Record<string, B> {
  const out: Record<string, B> = {};
  for (const [k, v] of Object.entries(m ?? {})) {
    out[k] = f(v);
  }
  return out;
}

function fromMetrics(w: WireMetrics | null | undefined): Metrics | null {
  if (!w) {
    return null;
  }
  return {
    scored: orNull(w.scored),
    errored: orNull(w.errored),
    timeouts: orNull(w.timeouts),
    excluded: orNull(w.excluded),
    recallAt: { ...(w.recall_at ?? {}) },
    mrr: orNull(w.mrr),
    meanCoverageAt: { ...(w.mean_coverage_at ?? {}) },
    latencyP50Ms: orNull(w.latency_p50_ms),
    latencyP95Ms: orNull(w.latency_p95_ms),
    timeToIndexS: orNull(w.time_to_index_s),
  };
}

function fromActiveRun(w: WireActiveRun | null | undefined): ActiveRun | null {
  if (!w) {
    return null;
  }
  return { id: orNull(w.id), status: toRunStatus(w.status), queuePosition: orNull(w.queue_position) };
}

function fromLatestCompleteRun(w: WireLatestCompleteRun | null | undefined): LatestCompleteRun | null {
  if (!w) {
    return null;
  }
  return {
    id: orNull(w.id),
    finishedAt: orNull(w.finished_at),
    fingerprint: orNull(w.fingerprint),
    goldenVersion: orNull(w.golden_version),
    corpusHash: orNull(w.corpus_hash),
    k: orNull(w.k),
    metricsStatus: toMetricsStatus(w.metrics_status),
    metrics: fromMetrics(w.metrics),
  };
}

function fromRecipe(w: WireRecipe): Recipe {
  return {
    name: w.name ?? "",
    configured: w.configured ?? false,
    endpoint: orNull(w.endpoint),
    reachable: orNull(w.reachable),
    fingerprint: orNull(w.fingerprint),
    probeError: orNull(w.probe_error),
    activeRun: fromActiveRun(w.active_run),
    latestCompleteRun: fromLatestCompleteRun(w.latest_complete_run),
  };
}

export function fromRecipes(w: WireRecipes): RecipesView {
  return {
    currentGoldenVersion: orNull(w?.current_golden_version),
    recipes: (w?.recipes ?? []).map(fromRecipe),
  };
}

function fromRun(w: WireRun): RunView {
  return {
    id: orNull(w.id),
    recipe: w.recipe ?? "",
    status: toRunStatus(w.status),
    queuePosition: orNull(w.queue_position),
    endpoint: orNull(w.endpoint),
    fingerprint: orNull(w.fingerprint),
    goldenVersion: orNull(w.golden_version),
    corpusHash: orNull(w.corpus_hash),
    analyticsSha: orNull(w.analytics_sha),
    k: orNull(w.k),
    failureReason: orNull(w.failure_reason),
    progress: w.progress ? { indexed: w.progress.indexed, total: w.progress.total } : null,
    createdAt: orNull(w.created_at),
    preparingStartedAt: orNull(w.preparing_started_at),
    firstXaddAt: orNull(w.first_xadd_at),
    allIndexedAt: orNull(w.all_indexed_at),
    finishedAt: orNull(w.finished_at),
  };
}

export function fromRunList(w: WireRunList): RunListItem[] {
  return (w?.runs ?? []).map((item) => ({
    ...fromRun(item),
    headlineMetrics: item.headline_metrics
      ? { recallAt: { ...(item.headline_metrics.recall_at ?? {}) }, mrr: orNull(item.headline_metrics.mrr) }
      : null,
  }));
}

export function fromRunDetail(w: WireRunDetail): RunDetail {
  return {
    ...fromRun(w),
    scorerVersion: orNull(w.scorer_version),
    metricsStatus: toMetricsStatus(w.metrics_status),
    metrics: fromMetrics(w.metrics),
  };
}

export function fromTrigger(w: WireTrigger): TriggerResult {
  return { ...fromRun(w), created: w.created ?? false };
}

function fromContext(w: WireContext): RetrievedContext {
  return {
    rank: orNull(w.rank),
    text: w.text ?? "",
    docHash: orNull(w.doc_hash),
    score: orNull(w.score),
    title: orNull(w.title),
    matchedSpans: w.matched_spans ? w.matched_spans.map(([s, e]) => [s, e] as [number, number]) : null,
  };
}

function hitFlags(w: Record<string, boolean | number> | null | undefined): PerK<boolean> {
  const out: PerK<boolean> = {};
  for (const [k, v] of Object.entries(w ?? {})) {
    if (v === true || v === 1) {
      out[k] = true;
    } else if (v === false || v === 0) {
      out[k] = false;
    }
  }
  return out;
}

function fromQuestionScores(w: WireQuestionScores | null | undefined): QuestionScores | null {
  if (!w) {
    return null;
  }
  return {
    hit: hitFlags(w.hit),
    coverage: { ...(w.coverage ?? {}) },
    rr: orNull(w.rr),
    firstHitRank: orNull(w.first_hit_rank),
  };
}

function fromQuestion(w: WireQuestion): QuestionEntry {
  return {
    id: w.id ?? "",
    question: orNull(w.question),
    type: orNull(w.type),
    latencyMs: orNull(w.latency_ms),
    error: orNull(w.error),
    excluded: orNull(w.excluded),
    contexts: w.contexts ? w.contexts.map(fromContext) : null,
    scores: fromQuestionScores(w.scores),
  };
}

export function fromQuestions(w: WireQuestions): QuestionsView {
  return {
    runId: orNull(w?.run_id),
    scorerVersion: orNull(w?.scorer_version),
    metricsStatus: toMetricsStatus(w?.metrics_status),
    goldenAvailable: w?.golden_available ?? false,
    questions: (w?.questions ?? []).map(fromQuestion),
  };
}

function fromPair(w: WireMetricPair | null | undefined): MetricPair {
  return { a: orNull(w?.a), b: orNull(w?.b), delta: orNull(w?.delta) };
}

function fromIdentity(w: WireCompareIdentity | null | undefined): CompareIdentity {
  return {
    id: orNull(w?.id),
    recipe: w?.recipe ?? "",
    fingerprint: orNull(w?.fingerprint),
    analyticsSha: orNull(w?.analytics_sha),
    finishedAt: orNull(w?.finished_at),
  };
}

function fromFlipEntry(w: WireFlipEntry): FlipEntry {
  return {
    id: w.id ?? "",
    question: orNull(w.question),
    aFirstHitRank: orNull(w.a_first_hit_rank),
    bFirstHitRank: orNull(w.b_first_hit_rank),
  };
}

function fromFlips(w: WireFlips): Flips {
  return {
    aOnlyCount: w?.a_only_count ?? 0,
    bOnlyCount: w?.b_only_count ?? 0,
    aOnly: (w?.a_only ?? []).map(fromFlipEntry),
    bOnly: (w?.b_only ?? []).map(fromFlipEntry),
  };
}

export function fromCompare(w: WireCompare): CompareView {
  const m = w?.metrics;
  const mc = w?.mcnemar;
  return {
    a: fromIdentity(w?.a),
    b: fromIdentity(w?.b),
    goldenVersion: orNull(w?.golden_version),
    corpusHash: orNull(w?.corpus_hash),
    k: orNull(w?.k),
    scorerVersion: orNull(w?.scorer_version),
    sameFingerprint: w?.same_fingerprint ?? false,
    nQuestions: orNull(w?.n_questions),
    metrics: {
      recallAt: mapValues(m?.recall_at, fromPair),
      mrr: fromPair(m?.mrr),
      meanCoverageAt: mapValues(m?.mean_coverage_at, fromPair),
      latencyP50Ms: fromPair(m?.latency_p50_ms),
      latencyP95Ms: fromPair(m?.latency_p95_ms),
      timeToIndexS: fromPair(m?.time_to_index_s),
    },
    flips: mapValues(w?.flips, fromFlips),
    mcnemar: mc
      ? {
          k: orNull(mc.k),
          nQuestions: orNull(mc.n_questions),
          aOnly: orNull(mc.a_only),
          bOnly: orNull(mc.b_only),
          discordant: orNull(mc.discordant),
          pValue: orNull(mc.p_value),
        }
      : null,
    mcnemarAbsentReason: orNull(w?.mcnemar_absent_reason),
  };
}

/** A trigger result as a plain run (eval-ui-run-control review round 1). */
export function withoutCreated(t: TriggerResult): RunView {
  const { created: _created, ...run } = t;
  return run;
}

/** The headline k for recall and coverage on S1 and S2 (design §3.1, §4.1). */
export const HEADLINE_K = "5";
