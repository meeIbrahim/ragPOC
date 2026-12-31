import { act, renderHook } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, test } from "vitest";
import { useCompareSelection } from "./useCompareSelection";

// PD5: the compare and q params in S4 (spec A3, A12, D1).

const search = () => new URLSearchParams(window.location.search);

function at(query: string) {
  window.history.replaceState(null, "", `/?${query}`);
}

interface P {
  flipIds: { a: string[]; b: string[] } | undefined;
  active: boolean;
}

const FLIPS = { a: ["q-0004"], b: ["q-0007"] };
const render = (initialProps: P) => renderHook((p: P) => useCompareSelection(p), { initialProps });

beforeEach(() => at("tab=eval&compare=7,8"));
afterEach(() => at(""));

describe("useCompareSelection", () => {
  test("reads the pair and the raw param", () => {
    const { result } = render({ flipIds: undefined, active: true });
    expect(result.current.param).toBe("7,8");
    expect(result.current.pair).toEqual({ a: 7, b: 8 });
    at("tab=eval&compare=");
    const empty = render({ flipIds: undefined, active: true });
    expect(empty.result.current.param).toBe("");
    expect(empty.result.current.pair).toBeNull();
  });

  test("setPair replaces compare and clears q; close clears both", () => {
    at("tab=eval&compare=7,8&q=q-0004");
    const len = window.history.length;
    const { result } = render({ flipIds: undefined, active: true });
    act(() => result.current.setPair({ a: 5, b: 8 }));
    expect(search().get("compare")).toBe("5,8");
    expect(search().has("q")).toBe(false);
    act(() => result.current.close());
    expect(search().has("compare")).toBe(false);
    expect(search().get("tab")).toBe("eval");
    expect(window.history.length).toBe(len);
  });

  test("openQuestion / closeQuestion write q", () => {
    const { result } = render({ flipIds: FLIPS, active: true });
    act(() => result.current.openQuestion("q-0007"));
    expect(search().get("q")).toBe("q-0007");
    expect(result.current.q).toBe("q-0007");
    expect(result.current.side).toBe("b");
    act(() => result.current.closeQuestion());
    expect(search().has("q")).toBe(false);
  });

  test("side is the flip column holding q", () => {
    at("tab=eval&compare=7,8&q=q-0004");
    expect(render({ flipIds: FLIPS, active: true }).result.current.side).toBe("a");
  });

  test("q is kept while flips are unknown, removed once known and missing it", () => {
    at("tab=eval&compare=7,8&q=q-0099");
    const view = render({ flipIds: undefined, active: true });
    expect(search().get("q")).toBe("q-0099");
    expect(view.result.current.side).toBeNull();
    view.rerender({ flipIds: FLIPS, active: true });
    expect(search().has("q")).toBe(false);
    expect(view.result.current.q).toBeNull();
  });

  test("no URL write while inactive; q reads null meanwhile", () => {
    at("tab=ask&compare=7,8&q=q-0099");
    const view = render({ flipIds: FLIPS, active: false });
    expect(search().get("q")).toBe("q-0099");
    expect(view.result.current.q).toBeNull();
    view.rerender({ flipIds: FLIPS, active: true });
    expect(search().has("q")).toBe(false);
  });
});
