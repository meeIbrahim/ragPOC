import type { EvalError } from "../api/eval";

// The "Can't refresh" line under data that is already on screen (design §3.3, eval-ui-shell A8).

export type RefreshReason = "unavailable" | "retrying";

export function refreshReason(error: EvalError): RefreshReason {
  return error.kind === "unavailable" ? "unavailable" : "retrying";
}

export function refreshText(reason: RefreshReason): string {
  return reason === "unavailable" ? "Can't refresh · evaluation service unavailable" : "Can't refresh · retrying";
}
