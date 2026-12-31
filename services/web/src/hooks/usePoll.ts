import { useCallback, useEffect, useLayoutEffect, useRef, useState } from "react";
import { EvalError } from "../api/eval";
import { usePageVisible } from "./usePageVisible";

export interface PollOptions<T> {
  /** null disables the hook. A new key drops data and error and fetches at once. */
  key: string | null;
  intervalMs: number;
  /** The caller's tab state; the hook also pauses on a hidden page. */
  active: boolean;
  /** True stops scheduling (a terminal run); refresh() still fetches. */
  isDone?: (data: T) => boolean;
}

export interface PollResult<T> {
  data: T | undefined;
  error: EvalError | undefined;
  /** True only while a request is in flight. */
  loading: boolean;
  /** Date.now() at the last success. */
  lastOkAt: number | undefined;
  refresh: () => void;
}

interface Snapshot<T> {
  key: string | null;
  data: T | undefined;
  error: EvalError | undefined;
  lastOkAt: number | undefined;
}

function asEvalError(e: unknown): EvalError {
  return e instanceof EvalError ? e : new EvalError("server", e instanceof Error ? e.message : String(e));
}

/**
 * Shared polling for the eval screens (eval-ui-shell A5, PD7). A setTimeout chain: the next fetch
 * is scheduled intervalMs after the previous one settles, so requests never overlap. It runs only
 * while key !== null, active and the page is visible; resuming fetches at once unless isDone holds.
 * A failure keeps data and lastOkAt. Unmount and key changes abort the in-flight request. A refresh()
 * during a request is queued and runs once after it settles (eval-ui-run-control PD2).
 */
export function usePoll<T>(fetcher: (signal: AbortSignal) => Promise<T>, options: PollOptions<T>): PollResult<T> {
  const { key, intervalMs, active, isDone } = options;
  const visible = usePageVisible();
  const [snap, setSnap] = useState<Snapshot<T>>({ key, data: undefined, error: undefined, lastOkAt: undefined });
  const [loading, setLoading] = useState(false);

  // A new key drops everything from the old one during render, before any frame shows it. Comparing
  // snap.key alone isn't enough: going A → B → A before B settles would bring A's old data back.
  const [renderedKey, setRenderedKey] = useState(key);
  if (renderedKey !== key) {
    setRenderedKey(key);
    setSnap({ key, data: undefined, error: undefined, lastOkAt: undefined });
  }

  // fetcher and isDone may change identity every render; the loop reads the latest through refs.
  const fetcherRef = useRef(fetcher);
  const isDoneRef = useRef(isDone);
  useLayoutEffect(() => {
    fetcherRef.current = fetcher;
    isDoneRef.current = isDone;
  });

  const keyRef = useRef<string | null>(null);
  const dataRef = useRef<T | undefined>(undefined);
  const intervalRef = useRef(intervalMs);
  const runningRef = useRef(false);
  const timer = useRef<ReturnType<typeof setTimeout> | undefined>(undefined);
  const ctrl = useRef<AbortController | null>(null);
  const runRef = useRef<() => void>(() => {});
  // A refresh() that arrived mid-request (PD2): run once more when that request settles.
  const pendingRef = useRef(false);

  const done = useCallback((): boolean => {
    const data = dataRef.current;
    return data !== undefined && (isDoneRef.current?.(data) ?? false);
  }, []);

  const schedule = useCallback(() => {
    clearTimeout(timer.current);
    timer.current = undefined;
    if (!runningRef.current || done()) {
      return;
    }
    timer.current = setTimeout(() => {
      timer.current = undefined;
      runRef.current();
    }, intervalRef.current);
  }, [done]);

  const run = useCallback(() => {
    const k = keyRef.current;
    if (ctrl.current || k === null) {
      return;
    }
    const c = new AbortController();
    ctrl.current = c;
    setLoading(true);
    let p: Promise<T>;
    try {
      p = fetcherRef.current(c.signal);
    } catch (e) {
      p = Promise.reject(e);
    }
    p.then(
      (data) => {
        if (c.signal.aborted || keyRef.current !== k) {
          return;
        }
        dataRef.current = data;
        setSnap({ key: k, data, error: undefined, lastOkAt: Date.now() });
      },
      (e: unknown) => {
        const error = asEvalError(e);
        if (c.signal.aborted || keyRef.current !== k || error.kind === "aborted") {
          return;
        }
        setSnap((s) => (s.key === k ? { ...s, error } : { key: k, data: undefined, error, lastOkAt: undefined }));
      },
    ).then(() => {
      // An aborted request was already cleaned up by whoever aborted it.
      if (c.signal.aborted) {
        return;
      }
      ctrl.current = null;
      setLoading(false);
      if (pendingRef.current) {
        pendingRef.current = false;
        runRef.current();
        return;
      }
      schedule();
    });
  }, [schedule]);
  useLayoutEffect(() => {
    runRef.current = run;
  }, [run]);

  useEffect(() => {
    intervalRef.current = intervalMs;
    if (keyRef.current !== key) {
      keyRef.current = key;
      dataRef.current = undefined;
    }
    runningRef.current = key !== null && active && visible;
    if (runningRef.current && !done()) {
      run();
    }
    return () => {
      runningRef.current = false;
      pendingRef.current = false;
      clearTimeout(timer.current);
      timer.current = undefined;
      if (ctrl.current) {
        ctrl.current.abort();
        ctrl.current = null;
        setLoading(false);
      }
    };
  }, [key, active, visible, intervalMs, run, done]);

  const refresh = useCallback(() => {
    if (ctrl.current) {
      pendingRef.current = true;
      return;
    }
    run();
  }, [run]);

  return { data: snap.data, error: snap.error, loading, lastOkAt: snap.lastOkAt, refresh };
}
