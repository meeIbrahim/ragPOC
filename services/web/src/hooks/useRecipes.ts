import { getRecipes } from "../api/eval";
import type { RecipesView } from "../api/evalTypes";
import { EVAL_RECIPES_POLL_MS } from "../limits";
import { usePoll, type PollResult } from "./usePoll";

/** S1 data (eval-ui-recipes A1): GET /eval/recipes every 10 s while the Evaluation tab is shown. */
export function useRecipes(active: boolean): PollResult<RecipesView> {
  return usePoll((signal) => getRecipes(signal), { key: "recipes", intervalMs: EVAL_RECIPES_POLL_MS, active });
}
