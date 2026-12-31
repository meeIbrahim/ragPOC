import { useEffect, useMemo, useRef } from "react";
import { listRuns } from "../api/eval";
import type { RunListItem } from "../api/evalTypes";
import { EVAL_HISTORY_RETRY_MS } from "../limits";
import { usePageVisible } from "./usePageVisible";
import { usePoll, type PollResult } from "./usePoll";

/**
 * S4 picker data (eval-ui-compare A1, D3, PD2): every recipe's runs, COMPLETE only. Like
 * useRunHistory a good load is never re-polled and a failed refetch retries. `signature` is S1's
 * latestCompleteRun ids: when it changes, one refetch (usePoll queues a refresh mid-request). An
 * empty signature means S1 has no data yet, so its first real value is not a change.
 */
export function useCompareRuns(active: boolean, signature: string): PollResult<RunListItem[]> {
  const result = usePoll((signal) => listRuns(undefined, signal), {
    key: "runs:*",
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

  const seen = useRef(signature);
  useEffect(() => {
    if (!active || signature === seen.current) {
      return;
    }
    const before = seen.current;
    seen.current = signature;
    if (before !== "") {
      refresh();
    }
  }, [active, signature, refresh]);

  const complete = useMemo(() => data?.filter((r) => r.status === "COMPLETE"), [data]);
  return { ...result, data: complete };
}
