import { describe, expect, test } from "vitest";
import { splitSpans, type Segment } from "./spans";

// Spec M1–M3 (eval-ui-questions A8).

const joined = (segs: Segment[]) => segs.map((s) => s.text).join("");
const TEXT = "abcdefghij";

describe("splitSpans", () => {
  test("M1 no spans or null gives one plain segment equal to the text", () => {
    expect(splitSpans(TEXT, null)).toEqual([{ text: TEXT, matched: false }]);
    expect(splitSpans(TEXT, [])).toEqual([{ text: TEXT, matched: false }]);
    expect(splitSpans("", null)).toEqual([{ text: "", matched: false }]);
  });

  test("M2 one span in the middle, at the start and at the end", () => {
    expect(splitSpans(TEXT, [[3, 6]])).toEqual([
      { text: "abc", matched: false },
      { text: "def", matched: true },
      { text: "ghij", matched: false },
    ]);
    expect(splitSpans(TEXT, [[0, 2]])).toEqual([
      { text: "ab", matched: true },
      { text: "cdefghij", matched: false },
    ]);
    expect(splitSpans(TEXT, [[8, 10]])).toEqual([
      { text: "abcdefgh", matched: false },
      { text: "ij", matched: true },
    ]);
    expect(splitSpans(TEXT, [[0, 10]])).toEqual([{ text: TEXT, matched: true }]);
  });

  test("M3 unsorted, overlapping and adjacent spans merge; ends clamp; empty and reversed drop", () => {
    expect(splitSpans(TEXT, [[6, 8], [1, 3], [2, 4]])).toEqual([
      { text: "a", matched: false },
      { text: "bcd", matched: true },
      { text: "ef", matched: false },
      { text: "gh", matched: true },
      { text: "ij", matched: false },
    ]);
    expect(splitSpans(TEXT, [[1, 3], [3, 5]])).toEqual([
      { text: "a", matched: false },
      { text: "bcde", matched: true },
      { text: "fghij", matched: false },
    ]);
    expect(splitSpans(TEXT, [[-4, 2], [8, 99]])).toEqual([
      { text: "ab", matched: true },
      { text: "cdefgh", matched: false },
      { text: "ij", matched: true },
    ]);
    expect(splitSpans(TEXT, [[4, 4], [6, 2], [20, 30]])).toEqual([{ text: TEXT, matched: false }]);

    const cases: [number, number][][] = [[[5, 1]], [[0, 3], [1, 2], [9, 12]], [[-1, -1]], [[2, 7], [3, 4], [7, 9]]];
    for (const spans of cases) {
      expect(joined(splitSpans(TEXT, spans))).toBe(TEXT);
    }
  });

  test("M3 non-integer and NaN offsets never throw", () => {
    expect(joined(splitSpans(TEXT, [[Number.NaN, 3], [1.5, 4.2]]))).toBe(TEXT);
  });
});

describe("splitSpans offsets are code points (analytics computes them on a Python str)", () => {
  test("a span after an astral character still covers the right text", () => {
    const text = "🙂 grace period 30s";
    // Code points: "🙂"=0, " "=1, "grace"=2..7, so "grace period" is [2, 14).
    expect(splitSpans(text, [[2, 14]])).toEqual([
      { text: "🙂 ", matched: false },
      { text: "grace period", matched: true },
      { text: " 30s", matched: false },
    ]);
    expect(joined(splitSpans(text, [[0, 1], [15, 99]]))).toBe(text);
    expect(splitSpans(text, [[0, 1]])[0]).toEqual({ text: "🙂", matched: true });
  });
});
