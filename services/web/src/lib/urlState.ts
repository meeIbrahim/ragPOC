import { useSyncExternalStore } from "react";

// Query-string state for the eval views (eval-ui-shell D1, A6, PD5). #3 wires only `tab`; #4–#7
// use the same helper for recipe, run, q and compare.

const CHANGE = "urlstatechange";

export function readParam(name: string): string | null {
  return new URLSearchParams(window.location.search).get(name);
}

/**
 * Sets the non-null values and deletes the null ones, keeping every other parameter, the path and
 * the hash. pushState fires no popstate, so this dispatches its own event for useUrlParam.
 */
export function writeParams(patch: Record<string, string | null>, mode: "push" | "replace"): void {
  const params = new URLSearchParams(window.location.search);
  for (const [key, value] of Object.entries(patch)) {
    if (value === null) {
      params.delete(key);
    } else {
      params.set(key, value);
    }
  }
  const search = params.toString();
  const url = `${window.location.pathname}${search ? `?${search}` : ""}${window.location.hash}`;
  if (mode === "push") {
    window.history.pushState(null, "", url);
  } else {
    window.history.replaceState(window.history.state, "", url);
  }
  window.dispatchEvent(new Event(CHANGE));
}

function subscribe(onChange: () => void): () => void {
  window.addEventListener("popstate", onChange);
  window.addEventListener(CHANGE, onChange);
  return () => {
    window.removeEventListener("popstate", onChange);
    window.removeEventListener(CHANGE, onChange);
  };
}

/** The parameter's current value; re-reads on writeParams and on Back/Forward. */
export function useUrlParam(name: string): string | null {
  return useSyncExternalStore(subscribe, () => readParam(name));
}
