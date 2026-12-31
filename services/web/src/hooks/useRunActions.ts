import { useCallback, useEffect, useLayoutEffect, useRef, useState } from "react";
import { cancelRun, EvalError, triggerRun } from "../api/eval";
import type { TriggerResult } from "../api/evalTypes";
import { actionErrorText } from "../lib/evalErrors";
import { useToast } from "../components/ui/Toast";
import { clearRunPin } from "./useRunSelection";

const START_FALLBACK = "Couldn't start the run. Try again.";
const CANCEL_FALLBACK = "Couldn't cancel the run. Try again.";

const asEvalError = (e: unknown) => (e instanceof EvalError ? e : new EvalError("server", String(e)));

export interface RunActions {
  /** The run the last trigger returned, until the caller sees it in history (plan PD6). */
  seed: TriggerResult | null;
  clearSeed: () => void;
  triggering: boolean;
  /** Id of the run being cancelled, if any. */
  cancelling: number | null;
  trigger: () => void;
  cancel: (id: number) => void;
}

/**
 * Run evaluation and Cancel (spec A5, A6). After an await the component may be gone (recipe
 * switch, A11): the toast still shows and S1 still refreshes, but the URL and this recipe's
 * history are left alone.
 */
export function useRunActions(
  recipe: string,
  refreshHistory: () => void,
  refreshRecipes: () => void,
): RunActions {
  const toast = useToast();
  const [seed, setSeed] = useState<TriggerResult | null>(null);
  const [triggering, setTriggering] = useState(false);
  const [cancelling, setCancelling] = useState<number | null>(null);
  const mounted = useRef(true);
  useEffect(() => {
    mounted.current = true;
    return () => {
      mounted.current = false;
    };
  }, []);

  // Latest callbacks without re-creating trigger / cancel every render.
  const refs = useRef({ refreshHistory, refreshRecipes });
  useLayoutEffect(() => {
    refs.current = { refreshHistory, refreshRecipes };
  });

  const trigger = useCallback(async () => {
    setTriggering(true);
    try {
      const run = await triggerRun(recipe);
      if (!run.created) {
        toast({ kind: "info", message: `Already queued as run #${run.id}.` });
      }
      refs.current.refreshRecipes();
      if (mounted.current) {
        setSeed(run);
        clearRunPin();
        refs.current.refreshHistory();
      }
    } catch (e) {
      const error = asEvalError(e);
      if (error.kind === "aborted") {
        return;
      }
      toast({ kind: "error", message: actionErrorText(error, START_FALLBACK) });
      if (error.kind === "notFound") {
        refs.current.refreshRecipes();
      }
    } finally {
      if (mounted.current) {
        setTriggering(false);
      }
    }
  }, [recipe, toast]);

  const cancel = useCallback(
    async (id: number) => {
      setCancelling(id);
      try {
        await cancelRun(id);
        toast({ kind: "info", message: `Run #${id} cancelled.` });
        refs.current.refreshRecipes();
        if (mounted.current) {
          setSeed((s) => (s?.id === id ? null : s));
          clearRunPin();
          refs.current.refreshHistory();
        }
      } catch (e) {
        const error = asEvalError(e);
        if (error.kind === "conflict") {
          toast({ kind: "info", message: `Run #${id} already started and can't be cancelled.` });
        } else if (error.kind !== "aborted") {
          toast({ kind: "error", message: actionErrorText(error, CANCEL_FALLBACK) });
          if (error.kind === "notFound" && mounted.current) {
            refs.current.refreshHistory();
          }
        }
      } finally {
        if (mounted.current) {
          setCancelling(null);
        }
      }
    },
    [toast],
  );

  const clearSeed = useCallback(() => setSeed(null), []);
  return {
    seed,
    clearSeed,
    triggering,
    cancelling,
    trigger: () => void trigger(),
    cancel: (id) => void cancel(id),
  };
}
