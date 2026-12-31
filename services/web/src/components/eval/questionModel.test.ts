import { describe, expect, test } from "vitest";
import { fromQuestions, type QuestionEntry, type WireQuestion } from "../../api/evalTypes";
import { questionsBody, wireContext, wireMissQuestion, wireQuestion } from "../../test/evalFixtures";
import { defaultK, middleTruncate, outcome, scoredKs, toDrawer, toQuestionRow } from "./questionModel";

// Spec Q1–Q4 and D1–D4 (eval-ui-questions A3, A4, A5, A7, D2).

const entry = (w: WireQuestion): QuestionEntry => {
  const q = fromQuestions(questionsBody([w])).questions[0];
  if (!q) {
    throw new Error("no question");
  }
  return q;
};
const HIT = entry(wireQuestion());
const MISS = entry(wireMissQuestion());
const ERRORED = entry(wireQuestion({ id: "q-0020", error: "deadline exceeded", contexts: null, scores: null }));
const EXCLUDED = entry(wireQuestion({ id: "q-0019", excluded: true, scores: null, contexts: [wireContext({ matched_spans: null })] }));
const UNSCORED = entry(wireQuestion({ excluded: null, scores: null }));
const GOLDEN = { goldenAvailable: true, goldenVersion: "v1" };

describe("Q outcome and row model", () => {
  test("Q1 outcome for each A3 row, error first", () => {
    expect(outcome(HIT, 5)).toEqual({ kind: "hit", rank: 1 });
    expect(outcome(entry(wireQuestion({ scores: { ...wireQuestion().scores!, first_hit_rank: null } })), 5)).toEqual({
      kind: "hit",
      rank: null,
    });
    expect(outcome(MISS, 5)).toEqual({ kind: "miss", rank: 7 });
    expect(outcome(MISS, 10)).toEqual({ kind: "hit", rank: 7 });
    expect(outcome(ERRORED, 5).kind).toBe("error");
    expect(outcome(EXCLUDED, 5).kind).toBe("excluded");
    expect(outcome(UNSCORED, 5).kind).toBe("notScored");
    expect(outcome(HIT, 7).kind).toBe("notScored");
    expect(outcome(HIT, null).kind).toBe("notScored");
    expect(outcome(entry(wireQuestion({ error: "boom", excluded: true, scores: null })), 5).kind).toBe("error");
  });

  test("Q2 scoredKs: ascending union of hit keys; empty when nothing is scored", () => {
    const view = fromQuestions(
      questionsBody([
        wireQuestion({ scores: { hit: { "10": true, "3": true }, coverage: {}, rr: 1, first_hit_rank: 1 } }),
        wireQuestion({ scores: { hit: { "1": false, "5": true }, coverage: {}, rr: 1, first_hit_rank: 2 } }),
        wireQuestion({ scores: null }),
      ]),
    );
    expect(scoredKs(view)).toEqual([1, 3, 5, 10]);
    expect(scoredKs(fromQuestions(questionsBody([wireQuestion({ scores: null })])))).toEqual([]);
    expect(scoredKs(undefined)).toEqual([]);
  });

  test("Q3 defaultK keeps the preferred k, else 5, else the largest; null when none", () => {
    expect(defaultK([1, 3, 5, 10], 10)).toBe(10);
    expect(defaultK([1, 3, 5], 10)).toBe(5);
    expect(defaultK([1, 3, 5], null)).toBe(5);
    expect(defaultK([1, 3], 10)).toBe(3);
    expect(defaultK([], 5)).toBeNull();
  });

  test("Q4 row: icon, word, text and accessible name", () => {
    expect(toQuestionRow(HIT, 5, true)).toEqual({
      id: "q-0003",
      icon: "hit",
      word: "rank 1",
      text: "What is the default termination grace period for a pod?",
      accessibleName: "q-0003, What is the default termination grace period for a pod?, hit at rank 1",
    });
    const miss = toQuestionRow(MISS, 5, true);
    expect([miss.icon, miss.word, miss.accessibleName]).toEqual(["miss", "miss", "q-0011, Which flag disables the borrow checker?, miss at k 5"]);
    expect(toQuestionRow(ERRORED, 5, true).word).toBe("error");
    expect(toQuestionRow(ERRORED, 5, true).accessibleName).toMatch(/, query failed$/);
    expect(toQuestionRow(EXCLUDED, 5, true).word).toBe("excluded");
    expect(toQuestionRow(UNSCORED, null, true).word).toBe("not scored");
    const noRank = toQuestionRow(entry(wireQuestion({ scores: { ...wireQuestion().scores!, first_hit_rank: null } })), 5, true);
    expect([noRank.word, noRank.accessibleName]).toEqual(["hit", "q-0003, What is the default termination grace period for a pod?, hit"]);

    const hidden = toQuestionRow(entry(wireQuestion({ question: null })), 5, false);
    expect(hidden.text).toBe("—");
    expect(hidden.accessibleName).toBe("q-0003, hit at rank 1");
    expect(toQuestionRow(HIT, 5, false).text).toBe("—");
  });
});

describe("D drawer model", () => {
  test("D1 header text per outcome", () => {
    expect(toDrawer(HIT, 5, GOLDEN).outcome).toEqual({ kind: "hit", text: "Hit at rank 1" });
    expect(toDrawer(MISS, 5, GOLDEN).outcome.text).toBe("Miss at k = 5 (first hit at rank 7)");
    const never = entry(wireMissQuestion({ scores: { hit: { "1": false, "10": false }, coverage: {}, rr: 0, first_hit_rank: null } }));
    expect(toDrawer(never, 1, GOLDEN).outcome.text).toBe("No hit in top 10");
    expect(toDrawer(ERRORED, 5, GOLDEN).outcome).toEqual({ kind: "error", text: "Query failed" });
    expect(toDrawer(EXCLUDED, 5, GOLDEN).outcome.text).toBe("Excluded");
    expect(toDrawer(UNSCORED, 5, GOLDEN).outcome.text).toBe("Not scored");
  });

  test("D2 meta line and coverage cells", () => {
    expect(toDrawer(HIT, 5, GOLDEN).meta).toBe("single_fact · 182 ms");
    expect(toDrawer(entry(wireQuestion({ type: null })), 5, GOLDEN).meta).toBe("182 ms");
    expect(toDrawer(entry(wireQuestion({ latency_ms: null })), 5, GOLDEN).meta).toBe("single_fact");
    expect(toDrawer(entry(wireQuestion({ type: null, latency_ms: null })), 5, GOLDEN).meta).toBeNull();
    expect(toDrawer(HIT, 5, GOLDEN).coverage).toEqual([
      { k: "1", value: "0.80" },
      { k: "3", value: "0.80" },
      { k: "5", value: "1.00" },
      { k: "10", value: "1.00" },
    ]);
    expect(toDrawer(UNSCORED, 5, GOLDEN).coverage).toBeNull();
  });

  test("D3 chunk groups split at k, sorted by rank, null rank last, empty group omitted", () => {
    const mixed = entry(
      wireQuestion({
        contexts: [
          wireContext({ rank: 7, title: "seven" }),
          wireContext({ rank: null, title: "none" }),
          wireContext({ rank: 2, title: "two" }),
          wireContext({ rank: 5, title: "five" }),
        ],
      }),
    );
    const at5 = toDrawer(mixed, 5, GOLDEN).groups;
    expect(at5.map((g) => [g.label, g.beyond, g.chunks.map((c) => c.title)])).toEqual([
      ["Within k = 5", false, ["two", "five"]],
      ["Beyond k = 5", true, ["seven", "none"]],
    ]);
    const at10 = toDrawer(mixed, 10, GOLDEN).groups;
    expect(at10.map((g) => [g.label, g.chunks.map((c) => c.title)])).toEqual([
      ["Within k = 10", ["two", "five", "seven"]],
      ["Beyond k = 10", ["none"]],
    ]);
    expect(toDrawer(HIT, 5, GOLDEN).groups.map((g) => g.label)).toEqual(["Within k = 5"]);
    expect(toDrawer(UNSCORED, null, GOLDEN).groups.map((g) => [g.label, g.beyond])).toEqual([["Retrieved chunks", false]]);
  });

  test("D4 notes per state", () => {
    const err = toDrawer(ERRORED, 5, GOLDEN);
    expect(err.notes).toEqual([
      { tone: "error", text: "deadline exceeded" },
      { tone: "plain", text: "This query failed, so nothing was retrieved." },
    ]);
    expect([err.groups, err.coverage]).toEqual([[], null]);
    expect(toDrawer(EXCLUDED, 5, GOLDEN).notes).toEqual([
      { tone: "plain", text: "Unanswerable question: excluded from Recall, MRR and coverage. Shown for inspection only." },
    ]);
    expect(toDrawer(UNSCORED, 5, GOLDEN).notes).toEqual([]);
    expect(toDrawer(entry(wireQuestion({ contexts: [] })), 5, GOLDEN).notes).toEqual([{ tone: "muted", text: "No chunks were returned." }]);
    expect(toDrawer(entry(wireQuestion({ contexts: null })), 5, GOLDEN).notes).toEqual([{ tone: "muted", text: "No chunks were returned." }]);

    const hidden = toDrawer(entry(wireQuestion({ question: null })), 5, { goldenAvailable: false, goldenVersion: "a".repeat(64) });
    expect(hidden.question).toBeNull();
    expect(hidden.notes).toEqual([{ tone: "muted", text: "Question text unavailable (golden set aaaaaaaa not on disk)." }]);
    expect(toDrawer(HIT, 5, { goldenAvailable: false, goldenVersion: null }).notes).toEqual([
      { tone: "muted", text: "Question text unavailable (golden set not on disk)." },
    ]);
  });

  test("middleTruncate keeps both ends within the limit", () => {
    expect(middleTruncate("short.md", 48)).toBe("short.md");
    const long = `${"a".repeat(30)}-middle-${"z".repeat(30)}.md`;
    const cut = middleTruncate(long, 48);
    expect(cut).toHaveLength(48);
    expect(cut.startsWith("aaaa")).toBe(true);
    expect(cut.endsWith("zz.md")).toBe(true);
    expect(cut).toContain("…");
  });
});
