import { expect, test } from "vitest";
import { DASH, fixed, metric3, ms, seconds1 } from "./format";

test("metric3: 3 decimals, or a dash for null, undefined and non-finite values", () => {
  expect(metric3(0.857)).toBe("0.857");
  expect(metric3(1)).toBe("1.000");
  expect(metric3(null)).toBe(DASH);
  expect(metric3(undefined)).toBe(DASH);
  expect(metric3(Number.NaN)).toBe(DASH);
});

test("ms: whole milliseconds with a unit, or a dash", () => {
  expect(ms(182)).toBe("182 ms");
  expect(ms(181.6)).toBe("182 ms");
  expect(ms(null)).toBe(DASH);
});

test("seconds1: one decimal with a unit, or a dash", () => {
  expect(seconds1(255.6)).toBe("255.6 s");
  expect(seconds1(3)).toBe("3.0 s");
  expect(seconds1(null)).toBe(DASH);
});

test("fixed: the given decimals, or a dash (eval-ui-questions PD4)", () => {
  expect(fixed(0.8, 2)).toBe("0.80");
  expect(fixed(0.71344, 4)).toBe("0.7134");
  expect(fixed(1, 2)).toBe("1.00");
  expect(fixed(null, 2)).toBe(DASH);
  expect(fixed(undefined, 4)).toBe(DASH);
  expect(fixed(Number.POSITIVE_INFINITY, 2)).toBe(DASH);
});
