import { useEffect, useLayoutEffect, useRef } from "react";
import { isTerminal, type ActiveRun, type RunDetail } from "../api/evalTypes";
import { statusAnnouncement, type SeenRun } from "../components/eval/runCardModel";
import { useAnnounce } from "../components/ui/LiveRegion";

/**
 * Status changes seen by polling the same run (spec A3, A9; plan PD7): announced once, and a
 * move to a terminal state calls `onTerminal` (refetch history and S1). A new run id only resets.
 */
export function useRunTransitions(run: RunDetail | undefined, onTerminal: () => void): void {
  const announce = useAnnounce();
  const prev = useRef<SeenRun | null>(null);
  const onTerminalRef = useRef(onTerminal);
  useLayoutEffect(() => {
    onTerminalRef.current = onTerminal;
  });

  useEffect(() => {
    if (!run) {
      return;
    }
    const p = prev.current;
    prev.current = { id: run.id, status: run.status };
    if (p === null || p.id !== run.id) {
      return;
    }
    const text = statusAnnouncement(p, run);
    if (text) {
      announce(text);
    }
    if (!isTerminal(p.status) && isTerminal(run.status)) {
      onTerminalRef.current();
    }
  }, [run, announce]);
}

/**
 * Spec D2 (plan PD8): S1 polls /recipes every 10 s. When this recipe's active_run changes between
 * two responses, a run started elsewhere may have appeared, so `onChange` refetches history once.
 * The first value only sets the baseline.
 */
export function useActiveRunChange(activeRun: ActiveRun | null, onChange: () => void): void {
  const sig = activeRun ? `${activeRun.id}:${activeRun.status}` : "none";
  const prev = useRef<string | null>(null);
  const onChangeRef = useRef(onChange);
  useLayoutEffect(() => {
    onChangeRef.current = onChange;
  });

  useEffect(() => {
    const p = prev.current;
    prev.current = sig;
    if (p !== null && p !== sig) {
      onChangeRef.current();
    }
  }, [sig]);
}
