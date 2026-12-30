import { TwoPanelLayout } from "../ui/TwoPanelLayout";
import styles from "./EvalView.module.css";

/**
 * The Evaluation tab frame (eval-ui-shell D2). #4 fills the Recipes panel and passes `active`
 * (true while this tab is selected) to usePoll; until then nothing here calls /eval/*.
 */
export function EvalView({ active }: { active: boolean }) {
  return (
    <TwoPanelLayout
      left={
        <section className={styles.panel} aria-labelledby="recipes-title" data-active={active}>
          <h2 id="recipes-title" className={styles.heading}>
            Recipes
          </h2>
        </section>
      }
      right={
        <section className={styles.panel} aria-label="Recipe details">
          <p className={styles.empty}>Select a recipe to see its runs.</p>
        </section>
      }
    />
  );
}
