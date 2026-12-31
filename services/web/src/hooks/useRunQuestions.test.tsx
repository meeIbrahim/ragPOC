import { act, renderHook, waitFor } from "@testing-library/react";
import type { ReactNode } from "react";
import { afterEach, beforeEach, describe, expect, test, vi } from "vitest";
import type { MetricsStatus } from "../api/evalTypes";
import { questionsBody, wireMissQuestion, wireQuestion } from "../test/evalFixtures";
import { fakeFetch, json, type FetchCall } from "../test/fakeFetch";
import { QuestionsCacheProvider, useRunQuestions } from "./useRunQuestions";

// Spec C1–C5 (eval-ui-questions A2, PD3).

let calls: FetchCall[];
let reply: (call: FetchCall) => Response | Promise<Response>;

const wrapper = ({ children }: { children: ReactNode }) => <QuestionsCacheProvider>{children}</QuestionsCacheProvider>;
const count = (id: number) => calls.filter((c) => c.url === `/eval/runs/${id}/questions`).length;

interface Args {
  runId: number | null;
  enabled?: boolean;
  active?: boolean;
  metricsStatus?: MetricsStatus;
}

function two(initial: Args) {
  return renderHook(
    (p: Args) => {
      const opts = { enabled: p.enabled ?? true, active: p.active ?? true, metricsStatus: p.metricsStatus };
      return [useRunQuestions(p.runId, opts), useRunQuestions(p.runId, { enabled: true, active: true })] as const;
    },
    { wrapper, initialProps: initial },
  );
}

beforeEach(() => {
  reply = (call) => {
    const id = Number(/runs\/(\d+)\//.exec(call.url)?.[1]);
    return json(200, questionsBody([id === 8 ? wireMissQuestion() : wireQuestion()], { run_id: id }));
  };
  calls = fakeFetch((call) => reply(call)).calls;
});
afterEach(() => {
  vi.unstubAllGlobals();
});

describe("useRunQuestions", () => {
  test("C1 two consumers of one run make one request; a later consumer reads the cache", async () => {
    const { result } = two({ runId: 7 });
    expect(result.current[0].loading).toBe(true);
    await waitFor(() => expect(result.current[0].data?.runId).toBe(7));
    expect(result.current[1].data?.runId).toBe(7);
    expect(count(7)).toBe(1);

    const late = renderHook(() => useRunQuestions(7, { enabled: true, active: true }), {
      wrapper: ({ children }) => <>{children}</>,
    });
    // A hook outside the provider has its own store, so it fetches (fallback, PD3).
    await waitFor(() => expect(late.result.current.data?.runId).toBe(7));
    expect(count(7)).toBe(2);
  });

  test("C2 nothing is fetched while enabled or active is false; once both are true it fetches once", async () => {
    const view = renderHook((p: Args) => useRunQuestions(p.runId, { enabled: p.enabled ?? true, active: p.active ?? true }), {
      wrapper,
      initialProps: { runId: 7, enabled: false, active: true } as Args,
    });
    expect(view.result.current.loading).toBe(false);
    view.rerender({ runId: 7, enabled: true, active: false });
    await act(async () => {});
    expect(count(7)).toBe(0);
    view.rerender({ runId: 7, enabled: true, active: true });
    await waitFor(() => expect(view.result.current.data).toBeDefined());
    view.rerender({ runId: 7, enabled: true, active: false });
    view.rerender({ runId: 7, enabled: true, active: true });
    await act(async () => {});
    expect(count(7)).toBe(1);
  });

  test("C3 an error is returned and not cached; refresh() refetches", async () => {
    reply = () => json(500, { detail: "boom" });
    const view = renderHook(() => useRunQuestions(7, { enabled: true, active: true }), { wrapper });
    await waitFor(() => expect(view.result.current.error?.kind).toBe("server"));
    expect(view.result.current.data).toBeUndefined();
    expect(view.result.current.loading).toBe(false);

    reply = () => json(200, questionsBody([wireQuestion()]));
    act(() => view.result.current.refresh());
    expect(view.result.current.loading).toBe(true);
    expect(view.result.current.error).toBeUndefined();
    await waitFor(() => expect(view.result.current.data?.questions).toHaveLength(1));
    expect(count(7)).toBe(2);
  });

  test("C4 a caller metricsStatus that differs from the cached payload refetches once; the same value does not", async () => {
    reply = () => json(200, questionsBody([wireQuestion({ scores: null })], { metrics_status: "stale" }));
    const view = renderHook((p: Args) => useRunQuestions(p.runId, { enabled: true, active: true, metricsStatus: p.metricsStatus }), {
      wrapper,
      initialProps: { runId: 7, metricsStatus: "stale" } as Args,
    });
    await waitFor(() => expect(view.result.current.data?.metricsStatus).toBe("stale"));
    view.rerender({ runId: 7, metricsStatus: "stale" });
    await act(async () => {});
    expect(count(7)).toBe(1);

    reply = () => json(200, questionsBody([wireQuestion()]));
    view.rerender({ runId: 7, metricsStatus: "current" });
    await waitFor(() => expect(view.result.current.data?.metricsStatus).toBe("current"));
    expect(count(7)).toBe(2);
    view.rerender({ runId: 7, metricsStatus: "current" });
    await act(async () => {});
    expect(count(7)).toBe(2);
  });

  test("C4 a refetch that still comes back stale does not loop", async () => {
    reply = () => json(200, questionsBody([wireQuestion({ scores: null })], { metrics_status: "stale" }));
    const view = renderHook((p: Args) => useRunQuestions(p.runId, { enabled: true, active: true, metricsStatus: p.metricsStatus }), {
      wrapper,
      initialProps: { runId: 7, metricsStatus: "current" } as Args,
    });
    await waitFor(() => expect(count(7)).toBe(2));
    await act(async () => {});
    expect(count(7)).toBe(2);
    expect(view.result.current.data?.metricsStatus).toBe("stale");
  });

  test("C5 switching run id never returns the previous run's data", async () => {
    let release: (r: Response) => void = () => {};
    const view = renderHook((p: Args) => useRunQuestions(p.runId, { enabled: true, active: true }), {
      wrapper,
      initialProps: { runId: 7 } as Args,
    });
    await waitFor(() => expect(view.result.current.data?.runId).toBe(7));

    reply = () => new Promise<Response>((r) => (release = r));
    view.rerender({ runId: 8 });
    expect(view.result.current.data).toBeUndefined();
    expect(view.result.current.loading).toBe(true);
    await act(async () => release(json(200, questionsBody([wireMissQuestion()], { run_id: 8 }))));
    await waitFor(() => expect(view.result.current.data?.runId).toBe(8));

    view.rerender({ runId: 7 });
    expect(view.result.current.data?.runId).toBe(7);
    view.rerender({ runId: null });
    expect(view.result.current.data).toBeUndefined();
    expect(count(7)).toBe(1);
  });
});
