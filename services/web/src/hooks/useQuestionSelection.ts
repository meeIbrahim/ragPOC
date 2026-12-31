import { useCallback, useEffect, useRef } from "react";
import { useUrlParam, writeParams } from "../lib/urlState";

const PARAM = "q";

interface Args {
  /** S2's shown run id. */
  shownId: number | null;
  /** Shown run loaded: true when COMPLETE or INCOMPLETE, false otherwise; undefined while loading. */
  questionable: boolean | undefined;
  /** The shown run's question ids; undefined while loading, so a deep link survives a slow load. */
  ids: string[] | undefined;
  /** The Evaluation tab is selected: the only time the URL is written (spec A9). */
  active: boolean;
}

/**
 * The open question lives in `?q=` and belongs to S2's shown run (design §2.2; eval-ui-questions
 * A9, PD6). It is removed when the shown run changes to another id, when that run has no questions
 * (not COMPLETE or INCOMPLETE) and when its loaded questions don't include it.
 */
export function useQuestionSelection({ shownId, questionable, ids, active }: Args) {
  const q = useUrlParam(PARAM);
  // The last shown run seen while active. The first one only sets it, so a deep link keeps q.
  const lastShown = useRef<number | null>(null);

  useEffect(() => {
    if (!active || shownId === null) {
      return;
    }
    const last = lastShown.current;
    lastShown.current = shownId;
    if (last !== null && last !== shownId && q !== null) {
      writeParams({ [PARAM]: null }, "replace");
    }
  }, [active, shownId, q]);

  const unknown = q !== null && (questionable === false || (ids !== undefined && !ids.includes(q)));
  useEffect(() => {
    if (active && unknown) {
      writeParams({ [PARAM]: null }, "replace");
    }
  }, [active, unknown]);

  const open = useCallback((id: string) => writeParams({ [PARAM]: id }, "replace"), []);
  const close = useCallback(() => writeParams({ [PARAM]: null }, "replace"), []);
  return { q: unknown ? null : q, open, close };
}
