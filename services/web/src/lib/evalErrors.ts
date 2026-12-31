import type { EvalError } from "../api/eval";

// The "Can't refresh" line under data that is already on screen (design §3.3, eval-ui-shell A8).

export type RefreshReason = "unavailable" | "retrying";

export function refreshReason(error: EvalError): RefreshReason {
  return error.kind === "unavailable" ? "unavailable" : "retrying";
}

export function refreshText(reason: RefreshReason): string {
  return reason === "unavailable" ? "Can't refresh · evaluation service unavailable" : "Can't refresh · retrying";
}

const UNREACHABLE_ACTION = "Couldn't reach the evaluation service. Try again.";
// The client's message when a response carried no usable detail (api/eval.ts messageFor).
const NO_DETAIL = /^HTTP \d+$/;

/**
 * Toast text for a failed trigger or cancel (eval-ui-run-control PD11). Analytics down or
 * unreachable reads the same either way; otherwise the server's detail (already sanitised by
 * analytics, design §4.6) or `fallback` when there is none.
 */
export function actionErrorText(error: EvalError, fallback: string): string {
  if (error.kind === "unavailable" || error.kind === "network") {
    return UNREACHABLE_ACTION;
  }
  return error.message === "" || NO_DETAIL.test(error.message) ? fallback : error.message;
}
