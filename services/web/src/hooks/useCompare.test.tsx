import { act, renderHook, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, test, vi } from "vitest";
import type { EvalErrorKind } from "../api/eval";
import { wireCompare } from "../test/evalFixtures";
import { fakeFetch, json, networkError, type FetchCall } from "../test/fakeFetch";
import { EVAL_HISTORY_RETRY_MS } from "../limits";
import type { Pair } from "../components/eval/compareModel";
import { useCompare } from "./useCompare";

// Spec H3, H4 and PD1 (no retry).

let calls: FetchCall[];
let reply: (call: FetchCall) => Response | Promise<Response>;

function pairOf(call: FetchCall): Pair {
  const q = new URL(call.url, "http://x").searchParams;
  return { a: Number(q.get("a")), b: Number(q.get("b")) };
}

const ok = (call: FetchCall) => {
  const p = pairOf(call);
  return json(200, wireCompare({ a: { ...wireCompare().a, id: p.a }, b: { ...wireCompare().b, id: p.b } }));
};

beforeEach(() => {
  reply = ok;
  calls = fakeFetch((call) => reply(call)).calls;
});
afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

interface P {
  pair: Pair | null;
  active: boolean;
}

const render = (initialProps: P) => renderHook((p: P) => useCompare(p.pair, p.active), { initialProps });

describe("useCompare", () => {
  test("H3 one request per pair; reactivating or re-rendering the same pair doesn't refetch", async () => {
    const view = render({ pair: { a: 7, b: 8 }, active: true });
    expect(view.result.current.loading).toBe(true);
    await waitFor(() => expect(view.result.current.data?.b.id).toBe(8));
    view.rerender({ pair: { a: 7, b: 8 }, active: false });
    view.rerender({ pair: { a: 7, b: 8 }, active: true });
    await act(async () => {});
    expect(calls.map((c) => c.url)).toEqual(["/eval/compare?a=7&b=8"]);
  });

  test("H3 nothing while inactive or with no pair", async () => {
    const view = render({ pair: { a: 7, b: 8 }, active: false });
    view.rerender({ pair: null, active: true });
    await act(async () => {});
    expect(calls).toHaveLength(0);
    expect(view.result.current.loading).toBe(false);
  });

  test("H3 a pair change aborts the in-flight request; only the newer result is returned", async () => {
    const pending: ((r: Response) => void)[] = [];
    reply = (call) => new Promise<Response>((resolve) => pending.push(() => resolve(ok(call))));
    const view = render({ pair: { a: 7, b: 8 }, active: true });
    await waitFor(() => expect(calls).toHaveLength(1));
    view.rerender({ pair: { a: 7, b: 5 }, active: true });
    await waitFor(() => expect(calls).toHaveLength(2));
    expect(calls[0]?.signal?.aborted).toBe(true);
    // The old pair's data never shows, even mid-request.
    expect(view.result.current.data).toBeUndefined();
    await act(async () => {
      pending[0]?.(new Response());
      pending[1]?.(new Response());
    });
    await waitFor(() => expect(view.result.current.data?.b.id).toBe(5));
  });

  test.each<[string, () => Response, EvalErrorKind, string]>([
    ["409", () => json(409, { detail: "runs are not comparable: k differs (10 vs 5)" }), "conflict", "runs are not comparable: k differs (10 vs 5)"],
    ["404", () => json(404, { detail: "run 8 not found" }), "notFound", "run 8 not found"],
    ["500", () => json(500, { detail: "boom" }), "server", "boom"],
    ["503", () => json(503, { detail: "evaluation service unavailable" }), "unavailable", "evaluation service unavailable"],
    ["network", networkError, "network", "Couldn't reach the evaluation service."],
  ])("H4 %s maps to its EvalError kind with the detail kept", async (_name, res, kind, message) => {
    reply = res;
    const view = render({ pair: { a: 7, b: 8 }, active: true });
    await waitFor(() => expect(view.result.current.error).toBeDefined());
    expect(view.result.current.error?.kind).toBe(kind);
    expect(view.result.current.error?.message).toBe(message);
    expect(view.result.current.loading).toBe(false);
  });

  test("PD1 a 409 is not retried; refresh() resends once", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    reply = () => json(409, { detail: "nope" });
    const view = render({ pair: { a: 7, b: 8 }, active: true });
    await waitFor(() => expect(view.result.current.error?.kind).toBe("conflict"));
    await act(async () => {
      vi.advanceTimersByTime(EVAL_HISTORY_RETRY_MS * 3);
    });
    expect(calls).toHaveLength(1);
    reply = ok;
    act(() => view.result.current.refresh());
    await waitFor(() => expect(view.result.current.data?.a.id).toBe(7));
    expect(view.result.current.error).toBeUndefined();
    expect(calls).toHaveLength(2);
  });
});
