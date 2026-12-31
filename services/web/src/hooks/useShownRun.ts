import { getRun } from "../api/eval";
import { isTerminal, type RunDetail } from "../api/evalTypes";
import { EVAL_RUN_POLL_MS } from "../limits";
import { usePoll, type PollResult } from "./usePoll";

/** The run in the S2 card (PD4): polled every 2 s until it is terminal (design §4). */
export function useShownRun(id: number | null, active: boolean): PollResult<RunDetail> {
  return usePoll((signal) => getRun(id ?? 0, signal), {
    key: id === null ? null : `run:${id}`,
    intervalMs: EVAL_RUN_POLL_MS,
    active,
    isDone: (run) => isTerminal(run.status),
  });
}
