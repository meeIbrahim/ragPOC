import { useCallback, useState } from "react";
import { useRecipeSelection } from "../../hooks/useRecipeSelection";
import { useRecipes } from "../../hooks/useRecipes";
import { QuestionsCacheProvider } from "../../hooks/useRunQuestions";
import { useUrlParam, writeParams } from "../../lib/urlState";
import { TwoPanelLayout } from "../ui/TwoPanelLayout";
import { ComparePanel } from "./ComparePanel";
import { RecipeDetail } from "./RecipeDetail";
import { RecipesPanel } from "./RecipesPanel";
import styles from "./EvalView.module.css";

/**
 * The Evaluation tab. `active` (this tab is selected) gates polling. S2 gets `recipes.refresh`, to
 * refetch S1 after a trigger, a cancel or a run that ends (eval-ui-recipes A8, eval-ui-run-control).
 * Any `compare` param, even empty, shows S4 in the right panel instead of S2, and S1 shows no
 * selection meanwhile (eval-ui-compare PD9).
 */
export function EvalView({ active }: { active: boolean }) {
  const recipes = useRecipes(active);
  const { selected, select } = useRecipeSelection(recipes.data?.recipes, active);
  // A deep-linked name with no data yet (slow or failed first load) shows nothing selected (PD10).
  const recipe = recipes.data && selected !== null ? recipes.data.recipes.find((r) => r.name === selected) : undefined;

  // The "hit @" k: page state, not in the URL, kept across runs and recipes (eval-ui-questions D2).
  // S4's flip k shares it (eval-ui-compare A9).
  const [preferredK, setPreferredK] = useState<number | null>(null);

  const comparing = useUrlParam("compare") !== null;
  const compareDisabled = !recipes.data || !recipes.data.recipes.some((r) => r.latestCompleteRun);
  // Opening S4 pushes, so Back closes it (design §2.2, spec A14); S4 writes the pair by replace.
  const openCompare = useCallback(() => writeParams({ compare: "", q: null }, "push"), []);

  return (
    <QuestionsCacheProvider>
      <TwoPanelLayout
        left={
          <RecipesPanel
            recipes={recipes}
            active={active}
            selected={comparing ? null : selected}
            onSelect={select}
            onCompare={openCompare}
            compareDisabled={compareDisabled}
          />
        }
        right={
          comparing ? (
            <section className={styles.panel} aria-label="Compare runs">
              <ComparePanel active={active} recipes={recipes.data} preferredK={preferredK} onK={setPreferredK} />
            </section>
          ) : (
            <section className={styles.panel} aria-label="Recipe details">
              {recipe ? (
                <RecipeDetail
                  key={recipe.name}
                  recipe={recipe}
                  currentGoldenVersion={recipes.data?.currentGoldenVersion ?? null}
                  active={active}
                  refreshRecipes={recipes.refresh}
                  preferredK={preferredK}
                  onK={setPreferredK}
                />
              ) : (
                <p className={styles.empty}>Select a recipe to see its runs.</p>
              )}
            </section>
          )
        }
      />
    </QuestionsCacheProvider>
  );
}
