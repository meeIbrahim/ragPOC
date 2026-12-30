import { act, renderHook } from "@testing-library/react";
import { afterEach, describe, expect, test } from "vitest";
import { readParam, useUrlParam, writeParams } from "./urlState";

afterEach(() => {
  history.replaceState(null, "", "/");
});

describe("U1 writeParams", () => {
  test("sets and deletes keys, keeps the others, the path and the hash", () => {
    history.replaceState(null, "", "/app?keep=1&tab=eval#frag");
    writeParams({ tab: null, recipe: "recipe b" }, "replace");
    expect(location.pathname).toBe("/app");
    expect(location.hash).toBe("#frag");
    expect(readParam("keep")).toBe("1");
    expect(readParam("tab")).toBeNull();
    expect(readParam("recipe")).toBe("recipe b");
  });

  test("push adds a history entry; replace does not", () => {
    const start = history.length;
    writeParams({ tab: "eval" }, "push");
    expect(history.length).toBe(start + 1);
    writeParams({ run: "7" }, "replace");
    expect(history.length).toBe(start + 1);
    expect(location.search).toBe("?tab=eval&run=7");
  });

  test("readParam is null for a missing key; deleting the last key leaves no search", () => {
    expect(readParam("nope")).toBeNull();
    writeParams({ tab: null }, "replace");
    expect(location.search).toBe("");
  });
});

describe("U2 useUrlParam", () => {
  test("updates on its own writes and on popstate", () => {
    const { result } = renderHook(() => useUrlParam("tab"));
    expect(result.current).toBeNull();

    act(() => writeParams({ tab: "eval" }, "push"));
    expect(result.current).toBe("eval");

    // jsdom's history.back() is async and fires no popstate in this setup, so simulate the
    // browser: move the URL, then dispatch popstate.
    act(() => {
      history.replaceState(null, "", "/");
      window.dispatchEvent(new PopStateEvent("popstate"));
    });
    expect(result.current).toBeNull();
  });
});
