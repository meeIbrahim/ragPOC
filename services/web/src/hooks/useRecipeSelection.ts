import { useCallback, useEffect } from "react";
import type { Recipe } from "../api/evalTypes";
import { useUrlParam, writeParams } from "../lib/urlState";

const PARAM = "recipe";

/**
 * The selected recipe lives in `?recipe=` (eval-ui-recipes A5, PD6). It is derived on render: the
 * param when it names a listed recipe, else the first configured recipe, else none. Before the
 * first load the raw param is kept, so a deep link survives a slow or failed first fetch. The URL
 * follows by replaceState (only tab changes and opening S4 push, design §2.2), and only while the
 * Evaluation tab is selected: the view stays mounted on Ask, and Back to Ask must not regain the
 * param (review round 1).
 */
export function useRecipeSelection(
  recipes: Recipe[] | undefined,
  active: boolean,
): { selected: string | null; select: (name: string) => void } {
  const param = useUrlParam(PARAM);

  let selected: string | null = param;
  if (recipes) {
    const listed = param !== null && recipes.some((r) => r.name === param);
    selected = listed ? param : (recipes.find((r) => r.configured)?.name ?? null);
  }

  useEffect(() => {
    if (active && recipes && selected !== param) {
      writeParams({ [PARAM]: selected }, "replace");
    }
  }, [active, recipes, selected, param]);

  // A run pin and an open question belong to one recipe (eval-ui-run-control PD14, eval-ui-questions A9).
  // Selecting a recipe also leaves S4 (eval-ui-compare D2).
  const select = useCallback((name: string) => writeParams({ [PARAM]: name, run: null, q: null, compare: null }, "replace"), []);
  return { selected, select };
}
