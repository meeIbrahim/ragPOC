import { useRecipeSelection } from "../../hooks/useRecipeSelection";
import { useRecipes } from "../../hooks/useRecipes";
import { TwoPanelLayout } from "../ui/TwoPanelLayout";
import { RecipesPanel } from "./RecipesPanel";
import styles from "./EvalView.module.css";

/**
 * The Evaluation tab. `active` (this tab is selected) gates polling. `recipes.refresh` is the
 * handle #5 passes to S2, to refetch S1 once after a trigger or cancel (eval-ui-recipes A8).
 */
export function EvalView({ active }: { active: boolean }) {
  const recipes = useRecipes(active);
  const { selected, select } = useRecipeSelection(recipes.data?.recipes, active);
  // A deep-linked name with no data yet (slow or failed first load) shows nothing selected (PD10).
  const shown = recipes.data ? selected : null;

  return (
    <TwoPanelLayout
      left={<RecipesPanel recipes={recipes} active={active} selected={selected} onSelect={select} />}
      right={
        <section className={styles.panel} aria-label="Recipe details">
          {shown === null ? (
            <p className={styles.empty}>Select a recipe to see its runs.</p>
          ) : (
            <h2 className={styles.heading} dir="auto">
              {shown}
            </h2>
          )}
        </section>
      }
    />
  );
}
