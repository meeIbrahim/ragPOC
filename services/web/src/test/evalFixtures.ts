import type {
  WireCompare,
  WireContext,
  WireFlips,
  WireLatestCompleteRun,
  WireMetrics,
  WireQuestion,
  WireQuestions,
  WireRecipe,
  WireRecipes,
  WireRun,
  WireRunDetail,
  WireRunList,
  WireRunListItem,
  WireTrigger,
} from "../api/evalTypes";

/** "Now" for eval tests; the default latest run finished 2 h before it. */
export const EVAL_T0 = Date.parse("2026-12-30T10:00:00Z");

export function wireMetrics(over: Partial<WireMetrics> = {}): WireMetrics {
  return {
    scored: 21,
    errored: 0,
    timeouts: 0,
    excluded: 4,
    recall_at: { "1": 0.524, "3": 0.762, "5": 0.857, "10": 0.905 },
    mrr: 0.617,
    mean_coverage_at: { "1": 0.4, "3": 0.6, "5": 0.701, "10": 0.75 },
    latency_p50_ms: 182,
    latency_p95_ms: 340,
    time_to_index_s: 255.6,
    ...over,
  };
}

export function wireLatest(over: Partial<WireLatestCompleteRun> = {}): WireLatestCompleteRun {
  return {
    id: 7,
    finished_at: "2026-12-30T08:00:00Z",
    fingerprint: "c988179f0a1b2c3d",
    golden_version: "v1",
    corpus_hash: "3f9a01c2aa",
    k: 10,
    metrics_status: "current",
    metrics: wireMetrics(),
    ...over,
  };
}

/** A configured, reachable recipe whose latest COMPLETE run is current (design §3.1 sample). */
export function wireRecipe(over: Partial<WireRecipe> = {}): WireRecipe {
  return {
    name: "recipe-a",
    configured: true,
    endpoint: "rag-server:50051",
    reachable: true,
    fingerprint: "c988179f0a1b2c3d",
    probe_error: null,
    active_run: null,
    latest_complete_run: wireLatest(),
    ...over,
  };
}

/** A recipe that only exists in run history (S20): not configured, not probed. */
export function wireHistoryRecipe(over: Partial<WireRecipe> = {}): WireRecipe {
  return wireRecipe({
    name: "recipe-old",
    configured: false,
    endpoint: null,
    reachable: null,
    fingerprint: null,
    latest_complete_run: wireLatest({ id: 2, fingerprint: "1a2b3c4d5e6f", golden_version: "v0" }),
    ...over,
  });
}

export function recipesBody(recipes: WireRecipe[], currentGoldenVersion: string | null = "v1"): WireRecipes {
  return { current_golden_version: currentGoldenVersion, recipes };
}

// ---- Runs (eval-ui-run-control PD16) ----

/** Run 7 of recipe-a, COMPLETE, matching wireLatest (finished 2 h before EVAL_T0). */
export function wireRun(over: Partial<WireRun> = {}): WireRun {
  return {
    id: 7,
    recipe: "recipe-a",
    status: "COMPLETE",
    queue_position: null,
    endpoint: "rag-server:50051",
    fingerprint: "c988179f0a1b2c3d",
    golden_version: "v1",
    corpus_hash: "3f9a01c2aa",
    analytics_sha: "2370d97e5f",
    k: 10,
    failure_reason: null,
    progress: null,
    created_at: "2026-12-30T07:50:00Z",
    preparing_started_at: "2026-12-30T07:50:01Z",
    first_xadd_at: "2026-12-30T07:54:00Z",
    all_indexed_at: "2026-12-30T07:54:16Z",
    finished_at: "2026-12-30T08:00:00Z",
    ...over,
  };
}

export function wireRunDetail(over: Partial<WireRunDetail> = {}): WireRunDetail {
  return {
    ...wireRun(),
    scorer_version: "s1",
    metrics_status: "current",
    metrics: wireMetrics(),
    ...over,
  };
}

/** A not-yet-terminal run detail: no scores, no finish time. */
export function wireActiveDetail(over: Partial<WireRunDetail> = {}): WireRunDetail {
  return wireRunDetail({
    id: 9,
    status: "PREPARING",
    created_at: "2026-12-30T09:59:00Z",
    preparing_started_at: "2026-12-30T09:59:01Z",
    first_xadd_at: null,
    all_indexed_at: null,
    finished_at: null,
    scorer_version: null,
    metrics_status: "none",
    metrics: null,
    ...over,
  });
}

export function wireRunListItem(over: Partial<WireRunListItem> = {}): WireRunListItem {
  return {
    ...wireRun(),
    headline_metrics: { recall_at: { "5": 0.857 }, mrr: 0.617 },
    ...over,
  };
}

export function runsBody(runs: WireRunListItem[]): WireRunList {
  return { runs };
}

export function wireTrigger(over: Partial<WireTrigger> = {}): WireTrigger {
  return {
    ...wireRun({
      id: 9,
      status: "QUEUED",
      queue_position: 1,
      created_at: "2026-12-30T10:00:00Z",
      preparing_started_at: null,
      first_xadd_at: null,
      all_indexed_at: null,
      finished_at: null,
    }),
    created: true,
    ...over,
  };
}

// ---- Questions (eval-ui-questions PD14) ----

export const CHUNK_TEXT =
  "When a pod is deleted the kubelet sends SIGTERM, then waits for the terminationGracePeriodSeconds, 30 seconds by default, before SIGKILL.";

/** Rank 1 chunk with one matched span over "terminationGracePeriodSeconds, 30 seconds by default". */
export function wireContext(over: Partial<WireContext> = {}): WireContext {
  return {
    rank: 1,
    text: CHUNK_TEXT,
    doc_hash: "9c1e44d0a7b3f2e1",
    score: 0.71344,
    title: "kubernetes-pods.md",
    matched_spans: [[68, 120]],
    ...over,
  };
}

/** q-0003: a hit at rank 1 at every k. Hit flags are 0/1, as analytics sends them. */
export function wireQuestion(over: Partial<WireQuestion> = {}): WireQuestion {
  return {
    id: "q-0003",
    question: "What is the default termination grace period for a pod?",
    type: "single_fact",
    latency_ms: 182,
    error: null,
    excluded: false,
    contexts: [wireContext()],
    scores: {
      hit: { "1": 1, "3": 1, "5": 1, "10": 1 },
      coverage: { "1": 0.8, "3": 0.8, "5": 1.0, "10": 1.0 },
      rr: 1.0,
      first_hit_rank: 1,
    },
    ...over,
  };
}

/** A miss at k <= 5 whose first hit is at rank 7. */
export function wireMissQuestion(over: Partial<WireQuestion> = {}): WireQuestion {
  return wireQuestion({
    id: "q-0011",
    question: "Which flag disables the borrow checker?",
    latency_ms: 211,
    contexts: [
      wireContext({ rank: 1, title: "rust-book-ch04.md", score: 0.6012, matched_spans: null, text: "Ownership rules are checked at compile time." }),
      wireContext({ rank: 7, title: "rust-reference-unsafe.md", score: 0.512, text: "There is no flag that turns off the borrow checker.", matched_spans: [[0, 50]] }),
    ],
    scores: {
      hit: { "1": 0, "3": 0, "5": 0, "10": 1 },
      coverage: { "1": 0, "3": 0, "5": 0, "10": 0.6 },
      rr: 1 / 7,
      first_hit_rank: 7,
    },
    ...over,
  });
}

// ---- Compare (eval-ui-compare PD11) ----

/** One flip column at k 5, as in the spec's API example. */
export function wireFlips(over: Partial<WireFlips> = {}): WireFlips {
  return {
    a_only_count: 1,
    b_only_count: 1,
    a_only: [{ id: "q-0004", question: "How do I drain a node?", a_first_hit_rank: 4, b_first_hit_rank: null }],
    b_only: [{ id: "q-0007", question: "How do I pin a crate version?", a_first_hit_rank: 7, b_first_hit_rank: 2 }],
    ...over,
  };
}

/** Run 7 (recipe-a) vs run 8 (recipe-b), comparable, flips at k 5 and 10. */
export function wireCompare(over: Partial<WireCompare> = {}): WireCompare {
  return {
    a: { id: 7, recipe: "recipe-a", fingerprint: "c988179f0a1b2c3d", analytics_sha: "2370d97e5f", finished_at: "2026-12-30T08:00:00Z" },
    b: { id: 8, recipe: "recipe-b", fingerprint: "5e6f7a8b9c0d1e2f", analytics_sha: "2370d97e5f", finished_at: "2026-12-30T09:00:00Z" },
    golden_version: "3f9a01c2aa55bb66",
    corpus_hash: "77aa88bb99cc00dd",
    k: 10,
    scorer_version: "s1",
    same_fingerprint: false,
    n_questions: 21,
    metrics: {
      recall_at: {
        "1": { a: 0.524, b: 0.381, delta: -0.143 },
        "3": { a: 0.762, b: 0.762, delta: 0 },
        "5": { a: 0.857, b: 0.905, delta: 0.048 },
        "10": { a: 0.905, b: 0.952, delta: 0.047 },
      },
      mrr: { a: 0.617, b: 0.466, delta: -0.151 },
      mean_coverage_at: { "5": { a: 0.701, b: 0.688, delta: -0.013 }, "10": { a: 0.75, b: 0.76, delta: 0.01 } },
      latency_p50_ms: { a: 182, b: 240, delta: 58 },
      latency_p95_ms: { a: 340, b: 411, delta: 71 },
      time_to_index_s: { a: 255.6, b: null, delta: null },
    },
    flips: {
      "5": wireFlips(),
      "10": wireFlips({
        a_only_count: 1,
        b_only_count: 0,
        a_only: [{ id: "q-0004", question: "How do I drain a node?", a_first_hit_rank: 4, b_first_hit_rank: null }],
        b_only: [],
      }),
    },
    mcnemar: { k: 5, n_questions: 21, a_only: 1, b_only: 1, discordant: 2, p_value: 1.0 },
    mcnemar_absent_reason: null,
    ...over,
  };
}

export function questionsBody(questions: WireQuestion[], over: Partial<WireQuestions> = {}): WireQuestions {
  return { run_id: 7, scorer_version: "s1", metrics_status: "current", golden_available: true, questions, ...over };
}
