import { useEffect } from "react";
import { listRuns } from "../api/eval";
import type { RunListItem } from "../api/evalTypes";
import { EVAL_HISTORY_RETRY_MS } from "../limits";
import { usePageVisible } from "./usePageVisible";
import { usePoll, type PollResult } from "./usePoll";

/**
 * S2 history (eval-ui-run-control PD3): GET /eval/runs?recipe= on recipe change and on refresh().
 * A good load is never re-polled (isDone holds once there is data); the refetch triggers are spec
 * A3 and D2. A failure retries every EVAL_HISTORY_RETRY_MS while the tab is shown: usePoll retries
 * a failed first load itself, and the effect below retries a failed refetch after data, so the
 * "Can't refresh · retrying" line is true (review round 1).
 */
export function useRunHistory(recipe: string | null, active: boolean): PollResult<RunListItem[]> {
  const result = usePoll((signal) => listRuns(recipe ?? "", signal), {
    key: recipe === null ? null : `runs:${recipe}`,
    intervalMs: EVAL_HISTORY_RETRY_MS,
    active,
    isDone: () => true,
  });
  const visible = usePageVisible();
  const { data, error, refresh } = result;
  const failedRefetch = data !== undefined && error !== undefined;

  useEffect(() => {
    if (!failedRefetch || !active || !visible) {
      return;
    }
    const t = setTimeout(refresh, EVAL_HISTORY_RETRY_MS);
    return () => clearTimeout(t);
  }, [failedRefetch, error, active, visible, refresh]);

  return result;
}
