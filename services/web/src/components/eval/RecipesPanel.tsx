import type { RecipesView } from "../../api/evalTypes";
import { useNow } from "../../hooks/useNow";
import type { PollResult } from "../../hooks/usePoll";
import { refreshReason } from "../../lib/evalErrors";
import { EVAL_NOW_TICK_MS } from "../../limits";
import { Button } from "../ui/Button";
import { InlineError } from "../ui/InlineError";
import { RefreshStatus } from "../ui/RefreshStatus";
import { ServiceUnavailable } from "../ui/ServiceUnavailable";
import { Skeleton } from "../ui/Skeleton";
import { RecipeList } from "./RecipeList";
import { toRecipeRow } from "./recipeRowModel";
import panel from "./EvalView.module.css";
import styles from "./RecipesPanel.module.css";

const SKELETON_ROWS = 2;

interface Props {
  recipes: PollResult<RecipesView>;
  selected: string | null;
  onSelect: (name: string) => void;
}

/** S1 (design §3): title, refresh line, and the loading / empty / error / list states (spec A4). */
export function RecipesPanel({ recipes, selected, onSelect }: Props) {
  const { data, error, loading, refresh } = recipes;
  const now = useNow(EVAL_NOW_TICK_MS);

  let body;
  if (!data) {
    if (error?.kind === "unavailable") {
      body = <ServiceUnavailable onRetry={refresh} retrying={loading} />;
    } else if (error) {
      body = (
        <div className={styles.error}>
          <InlineError>Couldn't load recipes.</InlineError>
          <Button variant="secondary" busy={loading} onClick={refresh}>
            Try again
          </Button>
        </div>
      );
    } else {
      body = (
        <div className={styles.skeletons}>
          {Array.from({ length: SKELETON_ROWS }, (_, i) => (
            <Skeleton key={i} className={styles.skeletonRow} />
          ))}
        </div>
      );
    }
  } else if (data.recipes.length === 0) {
    body = (
      <div className={styles.empty}>
        <p className={styles.emptyTitle}>No recipes configured.</p>
        <p className={styles.emptyHint}>
          Add a recipe under <code>[recipes]</code> in the analytics config and restart analytics.
        </p>
      </div>
    );
  } else {
    const rows = data.recipes.map((r) => toRecipeRow(r, data.currentGoldenVersion, now));
    body = <RecipeList rows={rows} selected={selected} onSelect={onSelect} />;
  }

  return (
    <section className={panel.panel} aria-labelledby="recipes-title">
      <div className={styles.head}>
        <h2 id="recipes-title" className={panel.heading}>
          Recipes
        </h2>
        {data && error && <RefreshStatus reason={refreshReason(error)} />}
      </div>
      <div className={styles.body}>{body}</div>
    </section>
  );
}
