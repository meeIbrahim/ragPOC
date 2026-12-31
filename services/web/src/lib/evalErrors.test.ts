import { expect, test } from "vitest";
import { EvalError, type EvalErrorKind } from "../api/eval";
import { actionErrorText, refreshReason, refreshText } from "./evalErrors";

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

test("actionErrorText (eval-ui-run-control PD11): unreachable kinds, server detail, or the fallback", () => {
  const fallback = "Couldn't start the run. Try again.";
  const unreachable = "Couldn't reach the evaluation service. Try again.";
  expect(actionErrorText(new EvalError("unavailable", "evaluation service unavailable", 503), fallback)).toBe(unreachable);
  expect(actionErrorText(new EvalError("network", "Couldn't reach the evaluation service."), fallback)).toBe(unreachable);
  expect(actionErrorText(new EvalError("conflict", "golden set invalid: drafts file holds 2 items", 409), fallback)).toBe(
    "golden set invalid: drafts file holds 2 items",
  );
  expect(actionErrorText(new EvalError("server", "HTTP 500", 500), fallback), "no detail").toBe(fallback);
  expect(actionErrorText(new EvalError("server", "", 500), fallback)).toBe(fallback);
});
