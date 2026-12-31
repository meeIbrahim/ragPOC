import { listRuns } from "../api/eval";
import type { RunListItem } from "../api/evalTypes";
import { EVAL_RECIPES_POLL_MS } from "../limits";
import { usePoll, type PollResult } from "./usePoll";

/**
 * S2 history (eval-ui-run-control PD3): GET /eval/runs?recipe= on recipe change and on refresh()
 * only. isDone always holds, so it never polls; the refetch triggers are spec A3 and D2.
 */
export function useRunHistory(recipe: string | null, active: boolean): PollResult<RunListItem[]> {
  return usePoll((signal) => listRuns(recipe ?? "", signal), {
    key: recipe === null ? null : `runs:${recipe}`,
    intervalMs: EVAL_RECIPES_POLL_MS,
    active,
    isDone: () => true,
  });
}
