import { act, renderHook } from "@testing-library/react";
import { StrictMode } from "react";
import { afterEach, beforeEach, describe, expect, test, vi } from "vitest";
import { EvalError } from "../api/eval";
import { setVisibility } from "../test/fixtures";
import { usePoll, type PollOptions } from "./usePoll";

const I = 2000;

async function tick(ms: number) {
  await act(async () => {
    await vi.advanceTimersByTimeAsync(ms);
  });
}

interface Call {
  key: string | null;
  signal: AbortSignal;
  resolve: (v: number) => void;
  reject: (e: unknown) => void;
}

/** A fetcher whose calls stay pending until the test settles them. */
function manual() {
  const calls: Call[] = [];
  const make = (key: string | null) => (signal: AbortSignal) =>
    new Promise<number>((resolve, reject) => {
      calls.push({ key, signal, resolve, reject });
      signal.addEventListener("abort", () => reject(new EvalError("aborted", "request aborted")));
    });
  return { calls, make };
}

/** A fetcher that answers 1, 2, 3, … at once. */
function counting() {
  let n = 0;
  const fn = vi.fn(async (_signal: AbortSignal) => ++n);
  return fn;
}

type Props = Partial<PollOptions<number>> & { fetcher: (signal: AbortSignal) => Promise<number> };

function setup(initial: Props, wrapper?: typeof StrictMode) {
  return renderHook(
    ({ fetcher, key = "k", intervalMs = I, active = true, isDone }: Props) =>
      usePoll(fetcher, { key, intervalMs, active, ...(isDone ? { isDone } : {}) }),
    { initialProps: initial, ...(wrapper ? { wrapper } : {}) },
  );
}

beforeEach(() => {
  vi.useFakeTimers();
  setVisibility("visible");
});
afterEach(() => {
  vi.useRealTimers();
  vi.restoreAllMocks();
});

describe("usePoll", () => {
  test("P1 fetches on mount, then intervalMs after the previous fetch settles", async () => {
    const fetcher = counting();
    const { result } = setup({ fetcher });
    expect(result.current.loading).toBe(true);
    await tick(0);
    expect(fetcher).toHaveBeenCalledTimes(1);
    expect(result.current.data).toBe(1);
    expect(result.current.loading).toBe(false);
    await tick(I - 1);
    expect(fetcher).toHaveBeenCalledTimes(1);
    await tick(1);
    expect(fetcher).toHaveBeenCalledTimes(2);
    expect(result.current.data).toBe(2);
  });

  test("P2 a fetch slower than intervalMs never overlaps the next one", async () => {
    let inFlight = 0;
    let maxInFlight = 0;
    const fetcher = vi.fn(
      (_signal: AbortSignal) =>
        new Promise<number>((resolve) => {
          inFlight++;
          maxInFlight = Math.max(maxInFlight, inFlight);
          setTimeout(() => {
            inFlight--;
            resolve(1);
          }, I * 3);
        }),
    );
    setup({ fetcher });
    await tick(I * 2);
    expect(fetcher).toHaveBeenCalledTimes(1);
    await tick(I);
    expect(fetcher, "settled at 3I, next is scheduled for 4I").toHaveBeenCalledTimes(1);
    await tick(I);
    expect(fetcher).toHaveBeenCalledTimes(2);
    await tick(I * 10);
    expect(maxInFlight).toBe(1);
  });

  test("P3 active=false stops fetching; active=true fetches at once and resumes", async () => {
    const fetcher = counting();
    const { rerender } = setup({ fetcher, active: false });
    await tick(I * 3);
    expect(fetcher).not.toHaveBeenCalled();
    rerender({ fetcher, active: true });
    await tick(0);
    expect(fetcher).toHaveBeenCalledTimes(1);
    await tick(I);
    expect(fetcher).toHaveBeenCalledTimes(2);
    rerender({ fetcher, active: false });
    await tick(I * 3);
    expect(fetcher).toHaveBeenCalledTimes(2);
    rerender({ fetcher, active: true });
    await tick(0);
    expect(fetcher).toHaveBeenCalledTimes(3);
  });

  test("P4 a hidden page stops fetching and keeps data; becoming visible fetches at once", async () => {
    const fetcher = counting();
    const { result } = setup({ fetcher });
    await tick(0);
    act(() => setVisibility("hidden"));
    await tick(I * 3);
    expect(fetcher).toHaveBeenCalledTimes(1);
    expect(result.current.data).toBe(1);
    act(() => setVisibility("visible"));
    await tick(0);
    expect(fetcher).toHaveBeenCalledTimes(2);
    await tick(I);
    expect(fetcher).toHaveBeenCalledTimes(3);
  });

  test("P5 isDone stops scheduling; refresh() still fetches once; resuming doesn't refetch", async () => {
    const fetcher = counting();
    const isDone = (n: number) => n >= 2;
    const { result, rerender } = setup({ fetcher, isDone });
    await tick(0);
    await tick(I);
    expect(result.current.data).toBe(2);
    await tick(I * 3);
    expect(fetcher).toHaveBeenCalledTimes(2);
    act(() => result.current.refresh());
    await tick(0);
    expect(fetcher).toHaveBeenCalledTimes(3);
    expect(result.current.data).toBe(3);
    await tick(I * 3);
    expect(fetcher).toHaveBeenCalledTimes(3);
    rerender({ fetcher, isDone, active: false });
    rerender({ fetcher, isDone, active: true });
    await tick(I);
    expect(fetcher, "done data: becoming active again doesn't fetch").toHaveBeenCalledTimes(3);
  });

  test("P6 a failure keeps data and lastOkAt and sets error; the next success clears it", async () => {
    let n = 0;
    const fetcher = vi.fn(async (_signal: AbortSignal) => {
      n++;
      if (n === 2) {
        throw new EvalError("unavailable", "evaluation service unavailable", 503);
      }
      return n;
    });
    const { result } = setup({ fetcher });
    await tick(0);
    const okAt = result.current.lastOkAt;
    expect(okAt).toBe(Date.now());
    expect(result.current.error).toBeUndefined();
    await tick(I);
    expect(result.current.data).toBe(1);
    expect(result.current.lastOkAt).toBe(okAt);
    expect(result.current.error?.kind).toBe("unavailable");
    await tick(I);
    expect(result.current.data).toBe(3);
    expect(result.current.error).toBeUndefined();
    expect(result.current.lastOkAt).toBe(Date.now());
  });

  test("P6 a non-EvalError failure is still an EvalError", async () => {
    const fetcher = vi.fn(async (_signal: AbortSignal): Promise<number> => {
      throw new TypeError("boom");
    });
    const { result } = setup({ fetcher });
    await tick(0);
    expect(result.current.error).toBeInstanceOf(EvalError);
    expect(result.current.error?.kind).toBe("server");
  });

  test("P7 unmount aborts the in-flight request and sets no state afterwards", async () => {
    const errors = vi.spyOn(console, "error");
    const { calls, make } = manual();
    const { result, unmount } = setup({ fetcher: make("k") });
    await tick(0);
    expect(calls).toHaveLength(1);
    const before = result.current;
    unmount();
    expect(calls[0]?.signal.aborted).toBe(true);
    calls[0]?.resolve(5);
    await tick(I * 3);
    expect(calls).toHaveLength(1);
    expect(result.current).toBe(before);
    expect(vi.getTimerCount()).toBe(0);
    expect(errors).not.toHaveBeenCalled();
  });

  test("P8 a key change aborts, clears data and error, and fetches for the new key", async () => {
    const { calls, make } = manual();
    const { result, rerender } = setup({ fetcher: make("a"), key: "a" });
    await tick(0);
    calls[0]?.resolve(1);
    await tick(0);
    expect(result.current.data).toBe(1);
    await tick(I);
    expect(calls).toHaveLength(2);
    rerender({ fetcher: make("b"), key: "b" });
    expect(result.current.data, "no frame shows the old key's data").toBeUndefined();
    expect(result.current.error).toBeUndefined();
    expect(result.current.lastOkAt).toBeUndefined();
    await tick(0);
    expect(calls[1]?.signal.aborted).toBe(true);
    expect(calls).toHaveLength(3);
    expect(calls[2]?.key).toBe("b");
    calls[1]?.resolve(99);
    calls[2]?.resolve(2);
    await tick(0);
    expect(result.current.data).toBe(2);
    expect(result.current.error, "aborted errors are never stored").toBeUndefined();
  });

  test("P8 returning to a key whose new request never settled shows nothing stale", async () => {
    const { calls, make } = manual();
    const { result, rerender } = setup({ fetcher: make("a"), key: "a" });
    await tick(0);
    calls[0]?.resolve(1);
    await tick(0);
    expect(result.current.data).toBe(1);
    rerender({ fetcher: make("b"), key: "b" });
    await tick(0);
    rerender({ fetcher: make("a"), key: "a" });
    expect(result.current.data, "A's old data must not come back").toBeUndefined();
    expect(result.current.lastOkAt).toBeUndefined();
    await tick(0);
    expect(calls.at(-1)?.key).toBe("a");
    calls.at(-1)?.resolve(2);
    await tick(0);
    expect(result.current.data).toBe(2);
  });

  test("P8 key=null makes no requests, and refresh() does nothing", async () => {
    const fetcher = counting();
    const { result } = setup({ fetcher, key: null });
    act(() => result.current.refresh());
    await tick(I * 3);
    expect(fetcher).not.toHaveBeenCalled();
    expect(result.current.loading).toBe(false);
  });

  // P9 rewritten by eval-ui-run-control PD2 (U6): a refresh asked for mid-request is queued, not
  // dropped, so a refetch after a trigger or cancel can't be lost. Requests still never overlap.
  test("P9/U6 refresh() while a request is in flight runs once more after it settles, never overlapping", async () => {
    const { calls, make } = manual();
    const { result } = setup({ fetcher: make("k"), isDone: () => true });
    await tick(0);
    expect(calls).toHaveLength(1);
    act(() => result.current.refresh());
    act(() => result.current.refresh());
    await tick(0);
    expect(calls, "no overlap while in flight").toHaveLength(1);
    calls[0]?.resolve(1);
    await tick(0);
    expect(calls, "two queued refreshes run as one").toHaveLength(2);
    calls[1]?.resolve(2);
    await tick(I * 3);
    expect(calls, "isDone holds: nothing more").toHaveLength(2);
    expect(result.current.data).toBe(2);
  });

  test("U6 a key change drops a queued refresh", async () => {
    const { calls, make } = manual();
    const { result, rerender } = setup({ fetcher: make("a"), key: "a", isDone: () => true });
    await tick(0);
    act(() => result.current.refresh());
    rerender({ fetcher: make("b"), key: "b", isDone: () => true });
    await tick(0);
    expect(calls.map((c) => c.key)).toEqual(["a", "b"]);
    calls[1]?.resolve(1);
    await tick(I);
    expect(calls.map((c) => c.key), "no queued run for a").toEqual(["a", "b"]);
  });

  test("P10 under StrictMode: the first mount's fetch is aborted, then one per interval, no timers after unmount", async () => {
    const seen: AbortSignal[] = [];
    let n = 0;
    const fetcher = vi.fn(async (signal: AbortSignal) => {
      seen.push(signal);
      return ++n;
    });
    const { unmount } = setup({ fetcher }, StrictMode);
    await tick(0);
    expect(seen).toHaveLength(2);
    expect(seen[0]?.aborted).toBe(true);
    expect(seen[1]?.aborted).toBe(false);
    await tick(I);
    expect(seen).toHaveLength(3);
    await tick(I);
    expect(seen).toHaveLength(4);
    unmount();
    expect(vi.getTimerCount()).toBe(0);
  });
});
