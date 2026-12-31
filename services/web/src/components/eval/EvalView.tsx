import { useState } from "react";
import { useRecipeSelection } from "../../hooks/useRecipeSelection";
import { useRecipes } from "../../hooks/useRecipes";
import { QuestionsCacheProvider } from "../../hooks/useRunQuestions";
import { TwoPanelLayout } from "../ui/TwoPanelLayout";
import { RecipeDetail } from "./RecipeDetail";
import { RecipesPanel } from "./RecipesPanel";
import styles from "./EvalView.module.css";

/**
 * The Evaluation tab. `active` (this tab is selected) gates polling. S2 gets `recipes.refresh`, to
 * refetch S1 after a trigger, a cancel or a run that ends (eval-ui-recipes A8, eval-ui-run-control).
 */
export function EvalView({ active }: { active: boolean }) {
  const recipes = useRecipes(active);
  const { selected, select } = useRecipeSelection(recipes.data?.recipes, active);
  // A deep-linked name with no data yet (slow or failed first load) shows nothing selected (PD10).
  const recipe = recipes.data && selected !== null ? recipes.data.recipes.find((r) => r.name === selected) : undefined;

  // The "hit @" k: page state, not in the URL, kept across runs and recipes (eval-ui-questions D2).
  const [preferredK, setPreferredK] = useState<number | null>(null);

  return (
    <QuestionsCacheProvider>
      <TwoPanelLayout
        left={<RecipesPanel recipes={recipes} active={active} selected={selected} onSelect={select} />}
        right={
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
        }
      />
    </QuestionsCacheProvider>
  );
}
