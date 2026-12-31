import { useCallback, useEffect } from "react";
import type { RunListItem } from "../api/evalTypes";
import { useUrlParam, writeParams } from "../lib/urlState";

const PARAM = "run";

function parse(raw: string | null): number | null {
  if (raw === null || !/^\d+$/.test(raw)) {
    return null;
  }
  const n = Number(raw);
  return n > 0 ? n : null;
}

/** Drops the pin, so the card follows the newest run again (spec D3). */
export function clearRunPin(): void {
  writeParams({ [PARAM]: null }, "replace");
}

/**
 * Which run S2 shows (spec D3, A2; plan PD5). A just-triggered run (`seedId`) wins; then `?run=`
 * when history lists it; else the newest run. Before history loads, the raw pin is kept so a deep
 * link survives a slow first fetch. A pin history doesn't list is removed, by replace and only
 * while the Evaluation tab is selected (same rule as the recipe param).
 */
export function useRunSelection(
  history: RunListItem[] | undefined,
  active: boolean,
  seedId: number | null,
): { shownId: number | null; pinned: boolean; pin: (id: number) => void } {
  const raw = useUrlParam(PARAM);
  const param = parse(raw);
  const listed = history !== undefined && param !== null && history.some((r) => r.id === param);

  let shownId: number | null;
  if (seedId !== null) {
    shownId = seedId;
  } else if (history === undefined) {
    shownId = param;
  } else {
    shownId = listed ? param : (history[0]?.id ?? null);
  }

  useEffect(() => {
    if (active && history !== undefined && raw !== null && !listed) {
      clearRunPin();
    }
  }, [active, history, raw, listed]);

  const newest = history?.[0]?.id ?? null;
  const pin = useCallback(
    (id: number) => writeParams({ [PARAM]: id === newest ? null : String(id) }, "replace"),
    [newest],
  );

  return { shownId, pinned: listed, pin };
}
