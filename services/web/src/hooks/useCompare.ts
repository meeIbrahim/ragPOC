import { useCallback, useEffect, useRef, useState } from "react";
import { getCompare, toEvalError, type EvalError } from "../api/eval";
import type { CompareView } from "../api/evalTypes";
import { pairString, parsePair, type Pair } from "../components/eval/compareModel";
import type { PollResult } from "./usePoll";

export type CompareResult = Omit<PollResult<CompareView>, "lastOkAt">;

interface Snapshot {
  key: string | null;
  data?: CompareView;
  error?: EvalError;
}

/**
 * GET /eval/compare for one pair (eval-ui-compare A1, PD1). Not usePoll: a 409 or 404 can never
 * succeed, so nothing is retried, and a COMPLETE pair never changes, so a result is never refetched
 * (D3). A pair change aborts the request in flight and drops the old pair's result at once (edge
 * case 15). refresh() resends after an error.
 */
export function useCompare(pair: Pair | null, active: boolean): CompareResult {
  const key = pair === null ? null : pairString(pair);
  const [snap, setSnap] = useState<Snapshot>({ key: null });
  const [loading, setLoading] = useState(false);
  const [attempt, setAttempt] = useState(0);
  // The key and attempt that last settled, so re-activating the tab doesn't refetch.
  const settled = useRef<{ key: string; attempt: number } | null>(null);

  useEffect(() => {
    const p = parsePair(key);
    if (key === null || p === null || !active || (settled.current?.key === key && settled.current.attempt === attempt)) {
      return;
    }
    const ctrl = new AbortController();
    setLoading(true);
    const settle = (next: Snapshot) => {
      settled.current = { key, attempt };
      setSnap(next);
      setLoading(false);
    };
    getCompare(p.a, p.b, ctrl.signal).then(
      (data) => {
        if (!ctrl.signal.aborted) {
          settle({ key, data });
        }
      },
      (e: unknown) => {
        const error = toEvalError(e);
        if (!ctrl.signal.aborted && error.kind !== "aborted") {
          settle({ key, error });
        }
      },
    );
    return () => {
      ctrl.abort();
      setLoading(false);
    };
  }, [key, active, attempt]);

  const refresh = useCallback(() => {
    settled.current = null;
    setAttempt((n) => n + 1);
  }, []);

  const current = snap.key === key && key !== null;
  return {
    data: current ? snap.data : undefined,
    // A retry keeps the error on screen until it settles; the caller shows its button busy.
    error: current ? snap.error : undefined,
    loading,
    refresh,
  };
}
