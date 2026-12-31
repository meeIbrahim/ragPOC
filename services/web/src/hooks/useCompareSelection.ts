import { useCallback, useEffect } from "react";
import { pairString, type Pair, type Side } from "../components/eval/compareModel";
import { useUrlParam, writeParams } from "../lib/urlState";

interface Args {
  /** The a-only and b-only ids at the current flip k; undefined while compare loads. */
  flipIds: { a: string[]; b: string[] } | undefined;
  /** The Evaluation tab is selected: the only time the URL is written (spec A3). */
  active: boolean;
}

/**
 * The S4 params (design §2.2; eval-ui-compare A3, D1, PD5), modelled on useQuestionSelection.
 * `compare=a,b` is the pair; `q` is the open flip. q is removed once the flips are known and it
 * isn't one: a reload at another k, a k change and an unknown deep link all go through that one
 * rule. Its column is the drawer's run: a question never changes column across k (spec D1).
 * ComparePanel reads and resolves `compare` itself: it needs the pair before the flips exist.
 */
export function useCompareSelection({ flipIds, active }: Args) {
  const raw = useUrlParam("q");

  const known = raw !== null && flipIds !== undefined && (flipIds.a.includes(raw) || flipIds.b.includes(raw));
  const unknown = raw !== null && flipIds !== undefined && !known;
  useEffect(() => {
    if (active && unknown) {
      writeParams({ q: null }, "replace");
    }
  }, [active, unknown]);

  const q = known ? raw : null;
  let side: Side | null = null;
  if (q !== null && flipIds) {
    side = flipIds.a.includes(q) ? "a" : "b";
  }

  const setPair = useCallback((p: Pair) => writeParams({ compare: pairString(p), q: null }, "replace"), []);
  const close = useCallback(() => writeParams({ compare: null, q: null }, "replace"), []);
  const openQuestion = useCallback((id: string) => writeParams({ q: id }, "replace"), []);
  const closeQuestion = useCallback(() => writeParams({ q: null }, "replace"), []);

  return { q, side, setPair, close, openQuestion, closeQuestion };
}
