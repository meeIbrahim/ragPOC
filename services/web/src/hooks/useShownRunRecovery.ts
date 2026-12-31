import { useEffect } from "react";
import { clearRunPin } from "./useRunSelection";

interface Inputs {
  /** The shown run's fetch returned 404. */
  notFound: boolean;
  /** A trigger seed is set, and whether history already lists its run. */
  seed: { listed: boolean } | null;
  pinned: boolean;
  clearSeed: () => void;
  refreshHistory: () => void;
}

/**
 * Keeps S2's shown run pointing at something real (spec A2; plan PD5, PD6; review round 1):
 * - a seed history lists is cleared, so history is the only source of truth from then on;
 * - on 404: a seed is dropped, else a pin falls back to the newest run, else history is stale
 *   (a cancel raced the refetch) and is refetched.
 */
export function useShownRunRecovery({ notFound, seed, pinned, clearSeed, refreshHistory }: Inputs): void {
  const seedSet = seed !== null;
  const seedListed = seed?.listed ?? false;

  useEffect(() => {
    if (seedListed) {
      clearSeed();
    }
  }, [seedListed, clearSeed]);

  useEffect(() => {
    if (!notFound) {
      return;
    }
    if (seedSet) {
      clearSeed();
    } else if (pinned) {
      clearRunPin();
    } else {
      refreshHistory();
    }
  }, [notFound, seedSet, pinned, clearSeed, refreshHistory]);
}
