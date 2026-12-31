import { describe, expect, test } from "vitest";
import { fromRunDetail, fromRunList, fromTrigger, type ActiveRun } from "../../api/evalTypes";
import { EVAL_T0, runsBody, wireActiveDetail, wireRunListItem, wireTrigger } from "../../test/evalFixtures";
import { blockingRun, toHistoryRow, withSeed, withShownRun } from "./historyRowModel";

const items = (...over: Parameters<typeof wireRunListItem>[0][]) => fromRunList(runsBody(over.map((o) => wireRunListItem(o))));
const one = (over: Parameters<typeof wireRunListItem>[0] = {}) => {
  const [item] = items(over);
  if (!item) {
    throw new Error("no item");
  }
  return item;
};
const row = (over: Parameters<typeof wireRunListItem>[0] = {}, shownId: number | null = null) =>
  toHistoryRow(one(over), shownId, EVAL_T0);

describe("H1 badge and text per status", () => {
  test("COMPLETE with headline metrics", () => {
    const r = row();
    expect(r.label).toBe("#7");
    expect(r.badge).toEqual({ status: "complete" });
    expect(r.metricsText).toBe("R@5 0.857  MRR 0.617");
    expect(r.reasonText).toBeNull();
  });

  test("COMPLETE with stale scores (no headline metrics) shows no numbers", () => {
    expect(row({ headline_metrics: null }).metricsText).toBeNull();
  });

  test("a missing R@5 or MRR is a dash", () => {
    expect(row({ headline_metrics: { recall_at: {}, mrr: null } }).metricsText).toBe("R@5 —  MRR —");
  });

  test("QUEUED with and without a position; active statuses read Running; no text", () => {
    expect(row({ id: 9, status: "QUEUED", queue_position: 2, headline_metrics: null }).badge).toEqual({
      status: "run-queued",
      label: "Queued #2",
    });
    expect(row({ id: 9, status: "QUEUED", queue_position: null, headline_metrics: null }).badge).toEqual({
      status: "run-queued",
      label: "Queued",
    });
    const running = row({ id: 9, status: "COLLECTING", headline_metrics: null });
    expect(running.badge).toEqual({ status: "running" });
    expect(running.metricsText).toBeNull();
    expect(running.reasonText).toBeNull();
  });

  test("INCOMPLETE and FAILED show the failure reason", () => {
    const failed = row({ id: 5, status: "FAILED", failure_reason: "corpus not indexed: 1 FAILED (CORRUPT_FILE)", headline_metrics: null });
    expect(failed.badge).toEqual({ status: "failed" });
    expect(failed.reasonText).toBe("corpus not indexed: 1 FAILED (CORRUPT_FILE)");
    expect(failed.metricsText).toBeNull();
    expect(row({ status: "INCOMPLETE", failure_reason: "3/25 queries errored", headline_metrics: null }).badge).toEqual({
      status: "incomplete",
    });
  });
});

describe("H2 relative time", () => {
  test("terminal runs use finished_at, others created_at, null drops it", () => {
    expect(row().time).toBe("2 h ago");
    expect(row({ status: "PREPARING", created_at: "2026-12-30T09:30:00Z", finished_at: null }).time).toBe("30 min ago");
    expect(row({ finished_at: null }).time).toBeNull();
  });
});

describe("H3 accessible name", () => {
  test("complete and shown", () => {
    expect(row({}, 7).accessibleName).toBe("Run 7, complete, 2 h ago, Recall@5 0.857, MRR 0.617, shown");
    expect(row({}, 7).shown).toBe(true);
    expect(row({}, 9).shown).toBe(false);
  });
  test("queued, running and failed hold the status detail and the full reason", () => {
    expect(row({ id: 9, status: "QUEUED", queue_position: 2, headline_metrics: null, created_at: "2026-12-30T10:00:00Z", finished_at: null }).accessibleName).toBe(
      "Run 9, queued, position 2, just now",
    );
    expect(row({ id: 9, status: "COLLECTING", headline_metrics: null, finished_at: null, created_at: null }).accessibleName).toBe(
      "Run 9, running: collecting",
    );
    expect(row({ id: 5, status: "FAILED", failure_reason: "recipe unreachable", headline_metrics: null }).accessibleName).toBe(
      "Run 5, failed, 2 h ago, recipe unreachable",
    );
  });
});

describe("H4 shown-run override, seed and the blocking run (plan PD9)", () => {
  test("withShownRun takes the polled status, position, progress and reason for the same id only", () => {
    const list = items({ id: 9, status: "QUEUED", queue_position: 1, headline_metrics: null }, {});
    const polled = fromRunDetail(wireActiveDetail({ id: 9, status: "PREPARING", progress: { indexed: 2, total: 14 } }));
    const merged = withShownRun(list, polled);
    expect(merged[0]?.status).toBe("PREPARING");
    expect(merged[0]?.queuePosition).toBeNull();
    expect(merged[0]?.progress).toEqual({ indexed: 2, total: 14 });
    expect(merged[1]).toBe(list[1]);
    expect(withShownRun(list, undefined)).toBe(list);
  });

  test("withSeed puts an unlisted trigger result first, and leaves a listed one alone", () => {
    const list = items({});
    const seed = fromTrigger(wireTrigger());
    expect(withSeed(list, seed).map((r) => r.id)).toEqual([9, 7]);
    expect(withSeed(list, seed)[0]?.headlineMetrics).toBeNull();
    const listed = items({ id: 9, status: "QUEUED", headline_metrics: null }, {});
    expect(withSeed(listed, seed)).toBe(listed);
    expect(withSeed(list, null)).toBe(list);
  });

  test("blockingRun: the first non-terminal item, else S1's active run, else null", () => {
    expect(blockingRun(items({ id: 9, status: "QUEUED", headline_metrics: null }, {}), null)).toEqual({ id: 9, queued: true });
    expect(blockingRun(items({ id: 9, status: "SCORING", headline_metrics: null }), null)).toEqual({ id: 9, queued: false });
    const s1: ActiveRun = { id: 10, status: "PREPARING", queuePosition: null };
    expect(blockingRun(items({}), s1)).toEqual({ id: 10, queued: false });
    expect(blockingRun(items({}), { ...s1, status: "QUEUED" })).toEqual({ id: 10, queued: true });
    expect(blockingRun(items({}), null)).toBeNull();
  });
});
