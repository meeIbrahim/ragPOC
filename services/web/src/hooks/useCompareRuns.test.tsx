import { act, renderHook, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, test, vi } from "vitest";
import { runsBody, wireRunListItem } from "../test/evalFixtures";
import { fakeFetch, json, type FetchCall } from "../test/fakeFetch";
import { useCompareRuns } from "./useCompareRuns";

// Spec H1, H2 (eval-ui-compare D3, PD2).

let calls: FetchCall[];

beforeEach(() => {
  calls = fakeFetch(() =>
    json(200, runsBody([wireRunListItem({ id: 7 }), wireRunListItem({ id: 9, status: "RUNNING" }), wireRunListItem({ id: 8, recipe: "recipe-b" })])),
  ).calls;
});
afterEach(() => {
  vi.unstubAllGlobals();
});

interface P {
  active: boolean;
  signature: string;
}

const render = (initialProps: P) => renderHook((p: P) => useCompareRuns(p.active, p.signature), { initialProps });

describe("useCompareRuns", () => {
  test("H1 one /eval/runs request with no query while active, COMPLETE runs only; none while inactive", async () => {
    const view = render({ active: false, signature: "a:7" });
    await act(async () => {});
    expect(calls).toHaveLength(0);
    view.rerender({ active: true, signature: "a:7" });
    await waitFor(() => expect(view.result.current.data?.map((r) => r.id)).toEqual([7, 8]));
    expect(calls.map((c) => c.url)).toEqual(["/eval/runs"]);
  });

  test("H2 the first signature fetches once; a changed signature refetches once; the same one doesn't", async () => {
    const view = render({ active: true, signature: "recipe-a:7|recipe-b:" });
    await waitFor(() => expect(view.result.current.data).toBeDefined());
    view.rerender({ active: true, signature: "recipe-a:7|recipe-b:" });
    await act(async () => {});
    expect(calls).toHaveLength(1);
    view.rerender({ active: true, signature: "recipe-a:7|recipe-b:8" });
    await waitFor(() => expect(calls).toHaveLength(2));
    await act(async () => {});
    expect(calls).toHaveLength(2);
  });

  test("an empty signature (no /recipes data yet) becoming real is not a change", async () => {
    const view = render({ active: true, signature: "" });
    await waitFor(() => expect(view.result.current.data).toBeDefined());
    view.rerender({ active: true, signature: "recipe-a:7" });
    await act(async () => {});
    expect(calls).toHaveLength(1);
  });
});
