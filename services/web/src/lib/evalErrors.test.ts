import { expect, test } from "vitest";
import { EvalError, type EvalErrorKind } from "../api/eval";
import { refreshReason, refreshText } from "./evalErrors";

test("T8 refreshReason: unavailable stays unavailable, every other kind reads as retrying", () => {
  expect(refreshReason(new EvalError("unavailable", "evaluation service unavailable", 503))).toBe("unavailable");
  const others: EvalErrorKind[] = ["notFound", "conflict", "invalid", "server", "network", "aborted"];
  for (const kind of others) {
    expect(refreshReason(new EvalError(kind, "x"))).toBe("retrying");
  }
});

test("T8 refreshText gives the design §3.3 copy", () => {
  expect(refreshText("unavailable")).toBe("Can't refresh · evaluation service unavailable");
  expect(refreshText("retrying")).toBe("Can't refresh · retrying");
});
