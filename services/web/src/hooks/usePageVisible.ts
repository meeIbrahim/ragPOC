import { useSyncExternalStore } from "react";

// useDocuments keeps its own copy of this (eval-ui-shell A1); new code uses the hook.

function subscribe(onChange: () => void): () => void {
  document.addEventListener("visibilitychange", onChange);
  return () => document.removeEventListener("visibilitychange", onChange);
}

function isVisible(): boolean {
  return document.visibilityState !== "hidden";
}

export function usePageVisible(): boolean {
  return useSyncExternalStore(subscribe, isVisible);
}
