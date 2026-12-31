import { describe, expect, test } from "vitest";
import { fromCompare, fromRecipes, fromRunList, type CompareView, type RunListItem, type WireRunListItem } from "../../api/evalTypes";
import { EVAL_T0, recipesBody, runsBody, wireCompare, wireFlips, wireLatest, wireRecipe, wireRunListItem } from "../../test/evalFixtures";
import {
  defaultPair,
  deltaRows,
  flipKs,
  flipRows,
  formatDelta,
  formatIndexSeconds,
  formatMs,
  formatRate,
  goneRunId,
  identityLine,
  mcnemarLines,
  pairString,
  parsePair,
  pickerGroups,
  resolvePair,
  signatureOf,
  type PickerGroup,
} from "./compareModel";

const HOUR = 3_600_000;
const ORDER = ["recipe-a", "recipe-b"];

/** A COMPLETE run of `recipe` on golden v1 that finished `hoursAgo` before EVAL_T0. */
function run(id: number, recipe: string, over: Partial<WireRunListItem> = {}, hoursAgo = 1): WireRunListItem {
  return wireRunListItem({ id, recipe, finished_at: new Date(EVAL_T0 - hoursAgo * HOUR).toISOString(), ...over });
}

function items(...wire: WireRunListItem[]): RunListItem[] {
  return fromRunList(runsBody(wire));
}

function groups(wire: WireRunListItem[], current: string | null = "v1", order = ORDER): PickerGroup[] {
  return pickerGroups(items(...wire), order, current, EVAL_T0);
}

function view(over: Parameters<typeof wireCompare>[0] = {}): CompareView {
  return fromCompare(wireCompare(over));
}

describe("K1 parsePair", () => {
  test.each([
    ["7,8", { a: 7, b: 8 }],
    ["7,7", { a: 7, b: 7 }],
  ])("%s is a pair", (param, pair) => {
    expect(parsePair(param)).toEqual(pair);
  });

  test.each([null, "", "7", "7,", ",8", "7,abc", "7,8,9", "-1,8", "1.5,8", " 7,8", "7, 8"])("%j is null", (param) => {
    expect(parsePair(param)).toBeNull();
  });

  test("pairString is the param form", () => {
    expect(pairString({ a: 7, b: 8 })).toBe("7,8");
  });
});

describe("K2 pickerGroups", () => {
  test("groups follow /recipes order, unknown recipes after them by name, empty groups omitted", () => {
    const g = groups([run(1, "zeta"), run(2, "recipe-b"), run(3, "alpha"), run(4, "recipe-a")]);
    expect(g.map((x) => x.recipe)).toEqual(["recipe-a", "recipe-b", "alpha", "zeta"]);
    // recipe-c is in /recipes but has no COMPLETE run.
    expect(groups([run(1, "recipe-a")], "v1", ["recipe-c", "recipe-a"]).map((x) => x.recipe)).toEqual(["recipe-a"]);
  });

  test("non-COMPLETE runs are dropped", () => {
    const g = groups([run(1, "recipe-a"), run(2, "recipe-a", { status: "RUNNING" }), run(3, "recipe-a", { status: "FAILED" })]);
    expect(g[0]?.options.map((o) => o.id)).toEqual([1]);
  });

  test("current-golden runs first, then old ones, each newest first by id", () => {
    const g = groups([
      run(1, "recipe-a"),
      run(5, "recipe-a", { golden_version: "v0" }),
      run(3, "recipe-a"),
      run(2, "recipe-a", { golden_version: "v0" }),
    ]);
    expect(g[0]?.options.map((o) => [o.id, o.current])).toEqual([
      [3, true],
      [1, true],
      [5, false],
      [2, false],
    ]);
  });

  test("option text: recipe, run id, relative finished time; old suffix with shortId", () => {
    const g = groups([run(7, "recipe-a", {}, 2), run(4, "recipe-a", { golden_version: "1a2b3c4d5e6f7a8b" }, 26)]);
    expect(g[0]?.options.map((o) => o.label)).toEqual([
      "recipe-a · run #7 · 2 h ago",
      "recipe-a · run #4 · 1 d ago (golden 1a2b3c4d, old)",
    ]);
  });

  test("no finished time drops the time part", () => {
    expect(groups([run(7, "recipe-a", { finished_at: null })])[0]?.options[0]?.label).toBe("recipe-a · run #7");
  });

  test("nothing is old when the current golden version is unknown", () => {
    const g = groups([run(1, "recipe-a", { golden_version: "v0" }), run(2, "recipe-a")], null);
    expect(g[0]?.options.every((o) => o.current)).toBe(true);
    expect(g[0]?.options.some((o) => o.label.includes("old"))).toBe(false);
  });

  test("a run with no headline metrics reads as scores stale", () => {
    const g = groups([run(7, "recipe-a", { headline_metrics: null }, 2)]);
    expect(g[0]?.options[0]?.label).toBe("recipe-a · run #7 · 2 h ago · scores stale");
  });
});

describe("K3 defaultPair", () => {
  test("two recipes: the newest run of each", () => {
    expect(defaultPair(groups([run(7, "recipe-a"), run(5, "recipe-a"), run(8, "recipe-b"), run(6, "recipe-b")]))).toEqual({ a: 7, b: 8 });
  });

  test("one recipe with two runs: its two newest", () => {
    expect(defaultPair(groups([run(3, "recipe-a"), run(9, "recipe-a"), run(5, "recipe-a")]))).toEqual({ a: 9, b: 5 });
  });

  test("current-golden runs are preferred over a newer old-golden run", () => {
    const g = groups([run(9, "recipe-a", { golden_version: "v0" }), run(7, "recipe-a"), run(8, "recipe-b")]);
    expect(defaultPair(g)).toEqual({ a: 7, b: 8 });
  });

  test("a recipe with only old runs is skipped while two current runs exist", () => {
    const g = groups([run(9, "recipe-a", { golden_version: "v0" }), run(7, "recipe-b"), run(6, "recipe-b")]);
    expect(defaultPair(g)).toEqual({ a: 7, b: 6 });
  });

  test("fewer than two current runs: the same rule over all COMPLETE runs", () => {
    const g = groups([run(9, "recipe-a", { golden_version: "v0" }), run(4, "recipe-a"), run(8, "recipe-b", { golden_version: "v0" })]);
    expect(defaultPair(g)).toEqual({ a: 9, b: 8 });
  });

  test("fewer than two runs: null", () => {
    expect(defaultPair(groups([run(7, "recipe-a")]))).toBeNull();
    expect(defaultPair([])).toBeNull();
  });
});

describe("PD3 resolvePair", () => {
  const g = groups([run(7, "recipe-a"), run(5, "recipe-a"), run(8, "recipe-b"), run(12, "recipe-b", { status: "RUNNING" })]);

  test("both ids are options: kept, including an old-golden run and the same run twice", () => {
    expect(resolvePair({ a: 5, b: 8 }, g)).toEqual({ a: 5, b: 8 });
    expect(resolvePair({ a: 7, b: 7 }, g)).toEqual({ a: 7, b: 7 });
    const old = groups([run(7, "recipe-a"), run(4, "recipe-a", { golden_version: "v0" }), run(8, "recipe-b")]);
    expect(resolvePair({ a: 4, b: 8 }, old)).toEqual({ a: 4, b: 8 });
  });

  test("an unknown or non-COMPLETE side falls back to its default", () => {
    expect(resolvePair({ a: 5, b: 99 }, g)).toEqual({ a: 5, b: 8 });
    expect(resolvePair({ a: 12, b: 5 }, g)).toEqual({ a: 7, b: 5 });
  });

  test("no parsed pair: both defaults", () => {
    expect(resolvePair(null, g)).toEqual({ a: 7, b: 8 });
  });

  test("a fallback that would equal the kept side takes the next default candidate", () => {
    expect(resolvePair({ a: 8, b: 99 }, g)).toEqual({ a: 8, b: 7 });
    expect(resolvePair({ a: 99, b: 7 }, g)).toEqual({ a: 8, b: 7 });
  });

  test("null when there are fewer than two runs", () => {
    expect(resolvePair({ a: 7, b: 7 }, groups([run(7, "recipe-a")]))).toBeNull();
  });
});

describe("K4 deltaRows", () => {
  test("row order and labels: Recall@k ascending, MRR, Coverage@5, latencies, time to index", () => {
    const { rows } = deltaRows(view());
    expect(rows.map((r) => r.label)).toEqual([
      "Recall@1",
      "Recall@3",
      "Recall@5",
      "Recall@10",
      "MRR",
      "Coverage@5",
      "Latency p50",
      "Latency p95",
      "Time to index",
    ]);
    expect(rows[0]).toMatchObject({ a: "0.524", b: "0.381", delta: "−0.143" });
    expect(rows[6]).toMatchObject({ a: "182 ms", b: "240 ms", delta: "+58 ms" });
  });

  test("coverage uses the largest k when 5 is absent", () => {
    const v = view();
    v.metrics.meanCoverageAt = { "1": { a: 0.4, b: 0.5, delta: 0.1 }, "3": { a: 0.6, b: 0.6, delta: 0 } };
    expect(deltaRows(v).rows.find((r) => r.label.startsWith("Coverage"))).toMatchObject({ label: "Coverage@3", a: "0.600", delta: "0.000" });
  });

  test("time to index null: dash cells and the already-indexed footnote naming that run", () => {
    const { rows, footnotes } = deltaRows(view());
    expect(rows[8]).toMatchObject({ a: "255.6 s", b: "—", delta: "—" });
    expect(footnotes).toEqual(["— not available: run #8 was already indexed, so it has no time to index."]);
  });

  test("any other null: the generic footnote, once per run", () => {
    const v = view();
    v.metrics.latencyP50Ms = { a: null, b: 240, delta: null };
    v.metrics.latencyP95Ms = { a: null, b: 411, delta: null };
    v.metrics.timeToIndexS = { a: 1, b: 2, delta: 1 };
    expect(deltaRows(v).footnotes).toEqual(["— not available for run #7."]);
  });

  test("no nulls: no footnotes", () => {
    const v = view();
    v.metrics.timeToIndexS = { a: 255.6, b: 302.4, delta: 46.8 };
    expect(deltaRows(v).footnotes).toEqual([]);
  });
});

describe("K5 formats", () => {
  test("rates", () => {
    expect(formatRate(0.857)).toBe("0.857");
    expect(formatRate(null)).toBe("—");
    expect(formatDelta(0.048, "rate")).toBe("+0.048");
    expect(formatDelta(-0.143, "rate")).toBe("\u22120.143");
    expect(formatDelta(0, "rate")).toBe("0.000");
    expect(formatDelta(-0.0001, "rate")).toBe("0.000");
  });

  test("latency", () => {
    expect(formatMs(182)).toBe("182 ms");
    expect(formatDelta(58, "ms")).toBe("+58 ms");
    expect(formatDelta(-12.4, "ms")).toBe("\u221212 ms");
    expect(formatDelta(0, "ms")).toBe("0 ms");
  });

  test("time to index", () => {
    expect(formatIndexSeconds(255.6)).toBe("255.6 s");
    expect(formatDelta(46.8, "s")).toBe("+46.8 s");
    expect(formatDelta(0, "s")).toBe("0.0 s");
  });

  test("null delta is a dash", () => {
    expect(formatDelta(null, "rate")).toBe("—");
    expect(formatMs(null)).toBe("—");
    expect(formatIndexSeconds(null)).toBe("—");
  });
});

describe("K6 mcnemarLines", () => {
  const m = (over: Partial<NonNullable<CompareView["mcnemar"]>> = {}) => ({
    k: 5,
    nQuestions: 21,
    aOnly: 0,
    bOnly: 6,
    discordant: 6,
    pValue: 0.03125,
    ...over,
  });

  test("significant: stats line and the counts sentence", () => {
    expect(mcnemarLines(m(), null)).toEqual({
      stats: "p = 0.031   n = 21   discordant 6 (A only 0, B only 6)",
      sentence: "A and B differ at Recall@5 (p < 0.05): B hits 6 questions A misses; A hits 0 that B misses.",
    });
  });

  test("not significant", () => {
    expect(mcnemarLines(m({ aOnly: 3, bOnly: 1, discordant: 4, pValue: 0.625 }), null)).toEqual({
      stats: "p = 0.625   n = 21   discordant 4 (A only 3, B only 1)",
      sentence: "No significant difference at Recall@5.",
    });
  });

  test("p below 0.001 and p = 1", () => {
    expect(mcnemarLines(m({ pValue: 0.0004 }), null).stats).toMatch(/^p < 0\.001 {3}n = 21/);
    expect(mcnemarLines(m({ aOnly: 0, bOnly: 0, discordant: 0, pValue: 1 }), null).stats).toBe(
      "p = 1.000   n = 21   discordant 0 (A only 0, B only 0)",
    );
  });

  test("absent: the reason verbatim, no stats", () => {
    expect(mcnemarLines(null, "primary k 5 not scored at k = 3")).toEqual({ stats: null, sentence: "primary k 5 not scored at k = 3" });
  });
});

describe("K7 flips", () => {
  test("flipKs ascending", () => {
    const v = view({ flips: { "10": wireFlips(), "1": wireFlips(), "5": wireFlips() } });
    expect(flipKs(v)).toEqual([1, 5, 10]);
  });

  test("flipRows: text, hitting side's rank, accessible name, counts", () => {
    const rows = flipRows(view(), 5);
    expect(rows.aCount).toBe(1);
    expect(rows.bCount).toBe(1);
    expect(rows.a).toEqual([
      { id: "q-0004", text: "How do I drain a node?", rank: "rank 4", accessibleName: "q-0004, How do I drain a node?, hit by A at rank 4" },
    ]);
    expect(rows.b[0]).toMatchObject({ rank: "rank 2", accessibleName: "q-0007, How do I pin a crate version?, hit by B at rank 2" });
  });

  test("null question or rank: dash, left out of the name", () => {
    const v = view({
      flips: { "5": wireFlips({ a_only: [{ id: "q-0009", question: null, a_first_hit_rank: null, b_first_hit_rank: null }] }) },
    });
    expect(flipRows(v, 5).a[0]).toEqual({ id: "q-0009", text: "—", rank: "—", accessibleName: "q-0009, hit by A" });
  });

  test("a k with no flips entry is empty", () => {
    expect(flipRows(view(), 3)).toEqual({ a: [], b: [], aCount: 0, bCount: 0 });
  });
});

describe("K8 goneRunId", () => {
  test.each([
    ["run 8 not found", 7, 8, ["b"]],
    ["run 8 not found", 8, 9, ["a"]],
    ["run 8 not found", 8, 8, ["a", "b"]],
    ["HTTP 404", 7, 8, ["a", "b"]],
    ["run 3 not found", 7, 8, ["a", "b"]],
  ] as const)("%j with a=%i b=%i → %j", (detail, a, b, sides) => {
    expect(goneRunId(detail, a, b)).toEqual(sides);
  });
});

describe("K9 identityLine and signatureOf (A6, D3)", () => {
  test("identity: short hashes, k and n; null parts left out", () => {
    expect(identityLine(view())).toBe("Golden 3f9a01c2 · corpus 77aa88bb · k 10 · 21 scored questions");
    expect(identityLine(view({ corpus_hash: null, n_questions: null }))).toBe("Golden 3f9a01c2 · k 10");
  });

  test("signature: recipe name and latest COMPLETE id per recipe; empty without data", () => {
    const recipes = fromRecipes(recipesBody([wireRecipe(), wireRecipe({ name: "recipe-b", latest_complete_run: null })]));
    expect(signatureOf(recipes)).toBe("recipe-a:7|recipe-b:");
    expect(signatureOf(fromRecipes(recipesBody([wireRecipe({ latest_complete_run: wireLatest({ id: 9 }) })])))).toBe("recipe-a:9");
    expect(signatureOf(undefined)).toBe("");
  });
});
