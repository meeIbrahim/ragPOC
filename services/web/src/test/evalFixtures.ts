import type { WireLatestCompleteRun, WireMetrics, WireRecipe, WireRecipes } from "../api/evalTypes";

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
