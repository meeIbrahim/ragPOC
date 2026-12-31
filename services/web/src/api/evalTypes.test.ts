import { describe, expect, test } from "vitest";
import {
  fromCompare,
  fromQuestions,
  fromRecipes,
  fromRunDetail,
  fromRunList,
  fromTrigger,
  isTerminal,
  toRunStatus,
  type RunStatus,
} from "./evalTypes";

const metrics = {
  scored: 24,
  errored: 1,
  timeouts: 0,
  excluded: 1,
  recall_at: { "1": 0.5, "5": 0.75 },
  mrr: 0.61,
  mean_coverage_at: { "1": 0.4, "5": 0.7 },
  latency_p50_ms: 120.5,
  latency_p95_ms: 410,
  time_to_index_s: 33.2,
};

const mappedMetrics = {
  scored: 24,
  errored: 1,
  timeouts: 0,
  excluded: 1,
  recallAt: { "1": 0.5, "5": 0.75 },
  mrr: 0.61,
  meanCoverageAt: { "1": 0.4, "5": 0.7 },
  latencyP50Ms: 120.5,
  latencyP95Ms: 410,
  timeToIndexS: 33.2,
};

const run = {
  id: 7,
  recipe: "baseline",
  status: "COLLECTING",
  queue_position: null,
  endpoint: "rag-server:50051",
  fingerprint: "fp-a",
  golden_version: "v1",
  corpus_hash: "c0ffee",
  analytics_sha: "abc123",
  k: 5,
  failure_reason: null,
  progress: { indexed: 3, total: 10 },
  created_at: "2026-12-30T10:00:00Z",
  preparing_started_at: "2026-12-30T10:00:01Z",
  first_xadd_at: "2026-12-30T10:00:02Z",
  all_indexed_at: null,
  finished_at: null,
};

const mappedRun = {
  id: 7,
  recipe: "baseline",
  status: "COLLECTING",
  queuePosition: null,
  endpoint: "rag-server:50051",
  fingerprint: "fp-a",
  goldenVersion: "v1",
  corpusHash: "c0ffee",
  analyticsSha: "abc123",
  k: 5,
  failureReason: null,
  progress: { indexed: 3, total: 10 },
  createdAt: "2026-12-30T10:00:00Z",
  preparingStartedAt: "2026-12-30T10:00:01Z",
  firstXaddAt: "2026-12-30T10:00:02Z",
  allIndexedAt: null,
  finishedAt: null,
};

describe("M1 fromRecipes", () => {
  test("maps a full /recipes body: golden version, active run, latest complete run with metrics", () => {
    const view = fromRecipes({
      current_golden_version: "v1",
      recipes: [
        {
          name: "baseline",
          configured: true,
          endpoint: "rag-server:50051",
          reachable: true,
          fingerprint: "fp-a",
          probe_error: null,
          active_run: { id: 9, status: "QUEUED", queue_position: 2 },
          latest_complete_run: {
            id: 7,
            finished_at: "2026-12-30T10:05:00Z",
            fingerprint: "fp-a",
            golden_version: "v1",
            corpus_hash: "c0ffee",
            k: 5,
            metrics_status: "current",
            metrics,
          },
        },
        {
          name: "recipe-b",
          configured: true,
          endpoint: "rag-server-b:50051",
          reachable: false,
          fingerprint: null,
          probe_error: "recipe-b unreachable",
          active_run: null,
          latest_complete_run: {
            id: 3,
            finished_at: "2026-12-29T10:05:00Z",
            fingerprint: "fp-b",
            golden_version: "v0",
            corpus_hash: "c0ffee",
            k: 5,
            metrics_status: "stale",
            metrics: null,
          },
        },
      ],
    });
    expect(view.currentGoldenVersion).toBe("v1");
    expect(view.recipes[0]).toEqual({
      name: "baseline",
      configured: true,
      endpoint: "rag-server:50051",
      reachable: true,
      fingerprint: "fp-a",
      probeError: null,
      activeRun: { id: 9, status: "QUEUED", queuePosition: 2 },
      latestCompleteRun: {
        id: 7,
        finishedAt: "2026-12-30T10:05:00Z",
        fingerprint: "fp-a",
        goldenVersion: "v1",
        corpusHash: "c0ffee",
        k: 5,
        metricsStatus: "current",
        metrics: mappedMetrics,
      },
    });
    expect(view.recipes[1]?.reachable).toBe(false);
    expect(view.recipes[1]?.probeError).toBe("recipe-b unreachable");
    expect(view.recipes[1]?.activeRun).toBeNull();
    expect(view.recipes[1]?.latestCompleteRun?.metricsStatus).toBe("stale");
    expect(view.recipes[1]?.latestCompleteRun?.metrics).toBeNull();
  });

  test("a history-only recipe and an empty body default, never crash", () => {
    const view = fromRecipes({
      current_golden_version: null,
      recipes: [
        {
          name: "old",
          configured: false,
          endpoint: null,
          reachable: null,
          fingerprint: null,
          probe_error: null,
          active_run: null,
          latest_complete_run: null,
        },
      ],
    });
    expect(view.currentGoldenVersion).toBeNull();
    expect(view.recipes[0]?.configured).toBe(false);
    expect(view.recipes[0]?.reachable).toBeNull();
    expect(view.recipes[0]?.latestCompleteRun).toBeNull();
    expect(fromRecipes({} as never)).toEqual({ currentGoldenVersion: null, recipes: [] });
  });

  test("an unknown metrics_status reads as none", () => {
    const view = fromRecipes({
      current_golden_version: "v1",
      recipes: [
        {
          name: "baseline",
          latest_complete_run: { id: 1, metrics_status: "weird", metrics: null },
        } as never,
      ],
    });
    expect(view.recipes[0]?.latestCompleteRun?.metricsStatus).toBe("none");
  });
});

describe("M2 fromRunList and fromRunDetail", () => {
  test("a run list item maps the run view and its headline metrics", () => {
    const list = fromRunList({
      runs: [
        { ...run, headline_metrics: { recall_at: { "5": 0.75 }, mrr: 0.61 } },
        { ...run, id: 8, status: "QUEUED", queue_position: 1, progress: null, headline_metrics: null },
      ],
    });
    expect(list).toHaveLength(2);
    expect(list[0]).toEqual({ ...mappedRun, headlineMetrics: { recallAt: { "5": 0.75 }, mrr: 0.61 } });
    expect(list[1]?.queuePosition).toBe(1);
    expect(list[1]?.progress).toBeNull();
    expect(list[1]?.headlineMetrics).toBeNull();
  });

  test("a run detail maps scorer version, metrics status and metrics", () => {
    const detail = fromRunDetail({
      ...run,
      status: "COMPLETE",
      finished_at: "2026-12-30T10:05:00Z",
      scorer_version: "s3",
      metrics_status: "current",
      metrics,
    });
    expect(detail).toEqual({
      ...mappedRun,
      status: "COMPLETE",
      finishedAt: "2026-12-30T10:05:00Z",
      scorerVersion: "s3",
      metricsStatus: "current",
      metrics: mappedMetrics,
    });
  });

  test("missing optional fields default to null, maps to {}", () => {
    const detail = fromRunDetail({ id: 1, recipe: "baseline", status: "QUEUED" } as never);
    expect(detail.queuePosition).toBeNull();
    expect(detail.progress).toBeNull();
    expect(detail.failureReason).toBeNull();
    expect(detail.finishedAt).toBeNull();
    expect(detail.metrics).toBeNull();
    expect(detail.metricsStatus).toBe("none");
    expect(detail.scorerVersion).toBeNull();
    const partial = fromRunDetail({
      ...run,
      metrics_status: "current",
      metrics: { scored: 1, recall_at: null } as never,
    } as never);
    expect(partial.metrics?.recallAt).toEqual({});
    expect(partial.metrics?.meanCoverageAt).toEqual({});
    expect(partial.metrics?.mrr).toBeNull();
    expect(fromRunList({} as never)).toEqual([]);
  });

  test("a trigger result is a run view plus created", () => {
    expect(fromTrigger({ ...run, status: "QUEUED", created: true })).toEqual({
      ...mappedRun,
      status: "QUEUED",
      created: true,
    });
    expect(fromTrigger({ ...run } as never).created).toBe(false);
  });
});

describe("M3 fromQuestions", () => {
  test("maps golden_available, excluded, context title and matched spans, and per-question scores", () => {
    const view = fromQuestions({
      run_id: 7,
      scorer_version: "s3",
      metrics_status: "current",
      golden_available: true,
      questions: [
        {
          id: "q1",
          question: "What is a pod?",
          type: "factoid",
          latency_ms: 140,
          error: null,
          excluded: false,
          contexts: [
            { rank: 1, text: "A pod is ...", doc_hash: "h1", score: 0.9, title: "Pods", matched_spans: [[0, 5]] },
            { rank: 2, text: "Other", doc_hash: "h2", score: 0.4, title: null, matched_spans: null },
          ],
          scores: { hit: { "1": true, "5": true }, coverage: { "1": 0.5, "5": 1 }, rr: 1, first_hit_rank: 1 },
        },
        {
          id: "q2",
          question: null,
          type: null,
          latency_ms: null,
          error: "recipe-b: deadline exceeded",
          excluded: true,
          contexts: null,
          scores: null,
        },
      ],
    });
    expect(view.runId).toBe(7);
    expect(view.scorerVersion).toBe("s3");
    expect(view.metricsStatus).toBe("current");
    expect(view.goldenAvailable).toBe(true);
    expect(view.questions[0]).toEqual({
      id: "q1",
      question: "What is a pod?",
      type: "factoid",
      latencyMs: 140,
      error: null,
      excluded: false,
      contexts: [
        { rank: 1, text: "A pod is ...", docHash: "h1", score: 0.9, title: "Pods", matchedSpans: [[0, 5]] },
        { rank: 2, text: "Other", docHash: "h2", score: 0.4, title: null, matchedSpans: null },
      ],
      scores: { hit: { "1": true, "5": true }, coverage: { "1": 0.5, "5": 1 }, rr: 1, firstHitRank: 1 },
    });
    expect(view.questions[1]).toEqual({
      id: "q2",
      question: null,
      type: null,
      latencyMs: null,
      error: "recipe-b: deadline exceeded",
      excluded: true,
      contexts: null,
      scores: null,
    });
  });

  test("an empty body and bare contexts default, never crash", () => {
    expect(fromQuestions({} as never)).toEqual({
      runId: null,
      scorerVersion: null,
      metricsStatus: "none",
      goldenAvailable: false,
      questions: [],
    });
    const view = fromQuestions({ questions: [{ id: "q1", contexts: [{}] }] } as never);
    expect(view.questions[0]?.excluded).toBeNull();
    expect(view.questions[0]?.contexts).toEqual([
      { rank: null, text: "", docHash: null, score: null, title: null, matchedSpans: null },
    ]);
  });
});

describe("M3 hit flags arrive as 0/1 (analytics score.py stores int(hit))", () => {
  test("fromQuestions maps 1/0 and true/false to booleans; anything else is dropped", () => {
    const view = fromQuestions({
      run_id: 1,
      scorer_version: "s1",
      metrics_status: "current",
      golden_available: true,
      questions: [
        {
          id: "q1",
          question: null,
          type: null,
          latency_ms: null,
          error: null,
          excluded: false,
          contexts: [],
          scores: { hit: { "1": 0, "3": 1, "5": true, "10": false, "20": "yes" }, coverage: {}, rr: null, first_hit_rank: 3 },
        },
      ],
    } as never);
    expect(view.questions[0]?.scores?.hit).toEqual({ "1": false, "3": true, "5": true, "10": false });
  });
});

describe("M4 fromCompare", () => {
  const pair = (a: number | null, b: number | null, delta: number | null) => ({ a, b, delta });
  const flips = {
    a_only_count: 1,
    b_only_count: 2,
    a_only: [{ id: "q3", question: "Q3?", a_first_hit_rank: 2, b_first_hit_rank: null }],
    b_only: [
      { id: "q1", question: null, a_first_hit_rank: null, b_first_hit_rank: 1 },
      { id: "q2", question: "Q2?", a_first_hit_rank: null, b_first_hit_rank: 4 },
    ],
  };
  const identity = (id: number, recipe: string) => ({
    id,
    recipe,
    fingerprint: `fp-${recipe}`,
    analytics_sha: "abc123",
    finished_at: "2026-12-30T10:05:00Z",
  });
  const body = {
    a: identity(3, "baseline"),
    b: identity(4, "recipe-b"),
    golden_version: "v1",
    corpus_hash: "c0ffee",
    k: 5,
    scorer_version: "s3",
    same_fingerprint: false,
    n_questions: 25,
    metrics: {
      recall_at: { "1": pair(0.4, 0.5, 0.1), "5": pair(0.7, 0.8, 0.1) },
      mrr: pair(0.5, 0.6, 0.1),
      mean_coverage_at: { "1": pair(0.3, 0.3, 0), "5": pair(0.6, null, null) },
      latency_p50_ms: pair(100, 90, -10),
      latency_p95_ms: pair(300, 280, -20),
      time_to_index_s: pair(null, null, null),
    },
    flips: { "1": flips, "5": flips },
  };

  test("maps identities, metric pairs with delta, flips per k and mcnemar", () => {
    const view = fromCompare({
      ...body,
      mcnemar: { k: 5, n_questions: 25, a_only: 1, b_only: 2, discordant: 3, p_value: 1 },
      mcnemar_absent_reason: null,
    });
    expect(view.a).toEqual({
      id: 3,
      recipe: "baseline",
      fingerprint: "fp-baseline",
      analyticsSha: "abc123",
      finishedAt: "2026-12-30T10:05:00Z",
    });
    expect(view.b.recipe).toBe("recipe-b");
    expect(view.goldenVersion).toBe("v1");
    expect(view.corpusHash).toBe("c0ffee");
    expect(view.k).toBe(5);
    expect(view.scorerVersion).toBe("s3");
    expect(view.sameFingerprint).toBe(false);
    expect(view.nQuestions).toBe(25);
    expect(view.metrics).toEqual({
      recallAt: { "1": pair(0.4, 0.5, 0.1), "5": pair(0.7, 0.8, 0.1) },
      mrr: pair(0.5, 0.6, 0.1),
      meanCoverageAt: { "1": pair(0.3, 0.3, 0), "5": pair(0.6, null, null) },
      latencyP50Ms: pair(100, 90, -10),
      latencyP95Ms: pair(300, 280, -20),
      timeToIndexS: pair(null, null, null),
    });
    expect(view.flips["5"]).toEqual({
      aOnlyCount: 1,
      bOnlyCount: 2,
      aOnly: [{ id: "q3", question: "Q3?", aFirstHitRank: 2, bFirstHitRank: null }],
      bOnly: [
        { id: "q1", question: null, aFirstHitRank: null, bFirstHitRank: 1 },
        { id: "q2", question: "Q2?", aFirstHitRank: null, bFirstHitRank: 4 },
      ],
    });
    expect(view.mcnemar).toEqual({ k: 5, nQuestions: 25, aOnly: 1, bOnly: 2, discordant: 3, pValue: 1 });
    expect(view.mcnemarAbsentReason).toBeNull();
  });

  test("an absent mcnemar keeps its reason; missing pairs default to nulls", () => {
    const view = fromCompare({
      ...body,
      metrics: { ...body.metrics, mrr: undefined } as never,
      mcnemar: null,
      mcnemar_absent_reason: "primary k 5 not scored at k = 3",
    });
    expect(view.mcnemar).toBeNull();
    expect(view.mcnemarAbsentReason).toBe("primary k 5 not scored at k = 3");
    expect(view.metrics.mrr).toEqual(pair(null, null, null));
    const empty = fromCompare({} as never);
    expect(empty.flips).toEqual({});
    expect(empty.metrics.recallAt).toEqual({});
    expect(empty.a.id).toBeNull();
  });
});

describe("M5 run status", () => {
  test("known statuses pass through; an unknown one reads as FAILED", () => {
    const known: RunStatus[] = ["QUEUED", "PREPARING", "COLLECTING", "SCORING", "COMPLETE", "INCOMPLETE", "FAILED"];
    for (const s of known) {
      expect(toRunStatus(s)).toBe(s);
    }
    expect(toRunStatus("REINDEXING")).toBe("FAILED");
    expect(toRunStatus(undefined)).toBe("FAILED");
    expect(fromRunDetail({ ...run, status: "REINDEXING" } as never).status).toBe("FAILED");
  });

  test("isTerminal holds only for COMPLETE, INCOMPLETE and FAILED", () => {
    expect(["QUEUED", "PREPARING", "COLLECTING", "SCORING"].map((s) => isTerminal(s as RunStatus))).toEqual([
      false,
      false,
      false,
      false,
    ]);
    expect(["COMPLETE", "INCOMPLETE", "FAILED"].map((s) => isTerminal(s as RunStatus))).toEqual([true, true, true]);
  });
});
