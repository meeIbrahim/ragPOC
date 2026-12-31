import { describe, expect, test } from "vitest";
import { fromRunDetail, fromTrigger, type RunStatus } from "../../api/evalTypes";
import { EVAL_T0, wireActiveDetail, wireMetrics, wireRunDetail, wireTrigger } from "../../test/evalFixtures";
import { seedDetail, statusAnnouncement, toRunCard, type StepModel } from "./runCardModel";

const complete = (over = {}) => fromRunDetail(wireRunDetail(over));
const active = (over = {}) => fromRunDetail(wireActiveDetail(over));
const card = (run = complete(), current: string | null = "v1") => toRunCard(run, current, EVAL_T0);
const states = (steps: StepModel[]) => steps.map((s) => `${s.label}:${s.state}:${s.icon ?? "-"}`);

describe("C1 run states (design §4.2)", () => {
  test("QUEUED: step 1 current with a clock, position line, cancellable, no metrics", () => {
    const c = card(active({ status: "QUEUED", queue_position: 2 }));
    expect(c.heading).toBe("Run #9 · Queued");
    expect(states(c.steps)).toEqual([
      "Queued:current:clock",
      "Preparing:todo:-",
      "Collecting:todo:-",
      "Scoring:todo:-",
      "Complete:todo:-",
    ]);
    expect(c.steps.filter((s) => s.state === "current")).toHaveLength(1);
    expect(c.detail).toEqual({ text: "Queued, position 2.", tone: "muted" });
    expect(c.cancellable).toBe(true);
    expect(c.metrics).toBeNull();
  });

  test("QUEUED without a position reads Queued.", () => {
    expect(card(active({ status: "QUEUED", queue_position: null })).detail?.text).toBe("Queued.");
  });

  test("PREPARING without progress, or with total 0: waiting line, no bar", () => {
    for (const progress of [null, { indexed: 0, total: 0 }]) {
      const c = card(active({ progress }));
      expect(states(c.steps).slice(0, 2)).toEqual(["Queued:done:check", "Preparing:current:spinner"]);
      expect(c.detail?.text).toBe("Uploading the eval corpus and waiting for the index…");
      expect(c.progress).toBeNull();
      expect(c.cancellable).toBe(false);
    }
  });

  test("PREPARING with progress: indexing line and a bar", () => {
    const c = card(active({ progress: { indexed: 9, total: 14 } }));
    expect(c.detail?.text).toBe("Indexing 9 of 14 documents");
    expect(c.progress).toEqual({ value: 9, max: 14, valueText: "9 of 14 documents indexed" });
  });

  test("COLLECTING and SCORING lines", () => {
    const collecting = card(active({ status: "COLLECTING" }));
    expect(states(collecting.steps).slice(0, 3)).toEqual(["Queued:done:check", "Preparing:done:check", "Collecting:current:spinner"]);
    expect(collecting.detail?.text).toBe("Asking the golden questions…");
    const scoring = card(active({ status: "SCORING" }));
    expect(scoring.steps[3]).toEqual({ label: "Scoring", state: "current", icon: "spinner" });
    expect(scoring.detail?.text).toBe("Scoring retrieved chunks…");
  });

  test("COMPLETE with current scores: four checks, success outcome, finished line, metrics", () => {
    const c = card();
    expect(c.heading).toBe("Run #7 · Complete");
    expect(states(c.steps)).toEqual([
      "Queued:done:check",
      "Preparing:done:check",
      "Collecting:done:check",
      "Scoring:done:check",
      "Complete:success:check",
    ]);
    expect(c.steps.some((s) => s.state === "current")).toBe(false);
    expect(c.detail).toEqual({ text: "Finished 2 h ago", tone: "muted" });
    expect(c.metrics).not.toBeNull();
    expect(c.notes).toEqual([]);
  });

  test("COMPLETE with stale scores: note, no metrics, no finished line", () => {
    const c = card(complete({ metrics_status: "stale", metrics: null }));
    expect(c.notes).toEqual(["Scored with an older scorer version. Metrics are hidden until this run is scored again."]);
    expect(c.metrics).toBeNull();
    expect(c.counts).toBeNull();
    expect(c.detail).toBeNull();
  });

  test("COMPLETE with no scores yet: its own note, no metrics", () => {
    const c = card(complete({ metrics_status: "none", metrics: null }));
    expect(c.notes).toEqual(["This run has no scores yet. Metrics show once it is scored."]);
    expect(c.metrics).toBeNull();
  });

  test("INCOMPLETE: steps muted without checks, error outcome, reason plus muted hint", () => {
    const c = card(complete({ status: "INCOMPLETE", failure_reason: "3/25 queries errored", metrics_status: "none", metrics: null }));
    expect(states(c.steps)).toEqual([
      "Queued:muted:-",
      "Preparing:muted:-",
      "Collecting:muted:-",
      "Scoring:muted:-",
      "Incomplete:error:half",
    ]);
    expect(c.detail).toEqual({ text: "3/25 queries errored", tone: "muted" });
    expect(c.hint).toBe("Incomplete runs are not scored and can't be compared.");
    expect(c.metrics).toBeNull();
  });

  test("FAILED: outcome only, reason in error tone", () => {
    const c = card(complete({ status: "FAILED", failure_reason: "corpus not indexed: 1 FAILED (CORRUPT_FILE)", metrics: null }));
    expect(states(c.steps)).toEqual([
      "Queued:muted:-",
      "Preparing:muted:-",
      "Collecting:muted:-",
      "Scoring:muted:-",
      "Failed:error:cross",
    ]);
    expect(c.detail).toEqual({ text: "corpus not indexed: 1 FAILED (CORRUPT_FILE)", tone: "error" });
    expect(c.hint).toBeNull();
  });
});

describe("C2 metrics grid", () => {
  test("headline R@5 and MRR; secondary: other ks in numeric order, then Coverage@5", () => {
    const m = card().metrics;
    expect(m?.headline).toEqual([
      { label: "Recall@5", value: "0.857" },
      { label: "MRR", value: "0.617" },
    ]);
    expect(m?.secondary).toEqual([
      { label: "Recall@1", value: "0.524" },
      { label: "Recall@3", value: "0.762" },
      { label: "Recall@10", value: "0.905" },
      { label: "Coverage@5", value: "0.701" },
    ]);
  });

  test("a k < 5 run leaves out Recall@5 and Coverage@5; a null MRR shows a dash", () => {
    const m = card(
      complete({
        k: 3,
        metrics: wireMetrics({ recall_at: { "1": 0.5, "3": 0.7 }, mean_coverage_at: { "1": 0.4, "3": 0.6 }, mrr: null }),
      }),
    ).metrics;
    expect(m?.headline).toEqual([{ label: "MRR", value: "—" }]);
    expect(m?.secondary).toEqual([
      { label: "Recall@1", value: "0.500" },
      { label: "Recall@3", value: "0.700" },
    ]);
  });
});

describe("C3 counts and operational lines", () => {
  test("counts without and with timeouts", () => {
    expect(card().counts).toBe("21 scored · 4 excluded (unanswerable) · 0 errored");
    expect(card(complete({ metrics: wireMetrics({ timeouts: 2, errored: 2 }) })).counts).toBe(
      "21 scored · 4 excluded (unanswerable) · 2 errored · 2 timed out",
    );
  });

  test("operational line; a null index time reads already indexed; a null latency is a dash", () => {
    expect(card().operational).toEqual({ text: "Latency p50 182 ms · p95 340 ms · Index 255.6 s", alreadyIndexed: false });
    expect(card(complete({ metrics: wireMetrics({ time_to_index_s: null, latency_p95_ms: null }) })).operational).toEqual({
      text: "Latency p50 182 ms · p95 — · Index —",
      alreadyIndexed: true,
    });
  });
});

describe("C4 identity and run details", () => {
  test("identity uses short ids and dashes", () => {
    expect(card().identity).toBe("Golden v1 · corpus 3f9a01c2 · k 10 · analytics 2370d97e");
    expect(card(active({ golden_version: null, corpus_hash: null, analytics_sha: null, k: null })).identity).toBe(
      "Golden — · corpus — · k — · analytics —",
    );
  });

  test("a hash golden version is shortened to 8 chars", () => {
    expect(card(complete({ golden_version: "8aee0f40c1d2e3f4" })).identity).toContain("Golden 8aee0f40 ·");
  });

  test("details show full values and UTC times, dashes for nulls", () => {
    expect(card().details).toEqual([
      { label: "Fingerprint", value: "c988179f0a1b2c3d" },
      { label: "Corpus hash", value: "3f9a01c2aa" },
      { label: "Analytics sha", value: "2370d97e5f" },
      { label: "Scorer version", value: "s1" },
      { label: "Created", value: "2026-12-30 07:50:00 UTC" },
      { label: "Started", value: "2026-12-30 07:50:01 UTC" },
      { label: "Indexed", value: "2026-12-30 07:54:16 UTC" },
      { label: "Finished", value: "2026-12-30 08:00:00 UTC" },
    ]);
    const queued = card(active({ status: "QUEUED" })).details;
    expect(queued.find((d) => d.label === "Finished")?.value).toBe("—");
    expect(queued.find((d) => d.label === "Scorer version")?.value).toBe("—");
  });
});

describe("C5 old golden note", () => {
  const OLD = "This run used golden set v1; the current set is v2. Run again to compare it with new runs.";
  test("shown on a COMPLETE run when the versions differ, with metrics", () => {
    const c = card(complete(), "v2");
    expect(c.notes).toEqual([OLD]);
    expect(c.metrics).not.toBeNull();
  });
  test("none when equal, when the current version is unknown, or for a non-COMPLETE run", () => {
    expect(card(complete(), "v1").notes).toEqual([]);
    expect(card(complete(), null).notes).toEqual([]);
    expect(card(complete({ status: "FAILED", metrics: null }), "v2").notes).toEqual([]);
  });
});

describe("C6 missing failure reason", () => {
  test("INCOMPLETE and FAILED with a null reason have no detail line", () => {
    expect(card(complete({ status: "INCOMPLETE", failure_reason: null, metrics: null })).detail).toBeNull();
    expect(card(complete({ status: "FAILED", failure_reason: null, metrics: null })).detail).toBeNull();
  });
});

describe("C7 statusAnnouncement (spec A9)", () => {
  const at = (status: RunStatus, over = {}) =>
    status === "COMPLETE" || status === "INCOMPLETE" || status === "FAILED"
      ? complete({ id: 9, status, ...over })
      : active({ status, ...over });

  test.each([
    ["QUEUED", "PREPARING", {}, "Run 9 is preparing"],
    ["PREPARING", "COLLECTING", {}, "Run 9 is collecting"],
    ["COLLECTING", "SCORING", {}, "Run 9 is scoring"],
    ["SCORING", "COMPLETE", {}, "Run 9 completed: Recall@5 0.857"],
    ["SCORING", "COMPLETE", { metrics_status: "stale", metrics: null }, "Run 9 completed"],
    ["SCORING", "COMPLETE", { metrics: wireMetrics({ recall_at: { "3": 0.7 } }) }, "Run 9 completed"],
    ["COLLECTING", "INCOMPLETE", { failure_reason: "3/25 queries errored", metrics: null }, "Run 9 is incomplete: 3/25 queries errored"],
    ["PREPARING", "FAILED", { failure_reason: "recipe unreachable", metrics: null }, "Run 9 failed: recipe unreachable"],
    ["PREPARING", "FAILED", { failure_reason: null, metrics: null }, "Run 9 failed"],
  ] as const)("%s → %s %o: %s", (from, to, over, text) => {
    expect(statusAnnouncement({ id: 9, status: from }, at(to, over))).toBe(text);
  });

  test("nothing on first load, same status, another run, or a queue position change", () => {
    expect(statusAnnouncement(null, at("PREPARING"))).toBeNull();
    expect(statusAnnouncement({ id: 9, status: "PREPARING" }, at("PREPARING"))).toBeNull();
    expect(statusAnnouncement({ id: 8, status: "QUEUED" }, at("PREPARING"))).toBeNull();
    expect(statusAnnouncement({ id: 9, status: "QUEUED" }, at("QUEUED", { queue_position: 1 }))).toBeNull();
  });
});

describe("seedDetail (plan PD6)", () => {
  test("a trigger result becomes an unscored run detail", () => {
    const d = seedDetail(fromTrigger(wireTrigger()));
    expect(d.id).toBe(9);
    expect(d.status).toBe("QUEUED");
    expect(d.metricsStatus).toBe("none");
    expect(d.metrics).toBeNull();
    expect(d.scorerVersion).toBeNull();
    expect("created" in d).toBe(false);
  });
});
