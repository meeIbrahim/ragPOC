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
const COMPARE_HELPER_ID = "compare-helper";

interface Props {
  recipes: PollResult<RecipesView>;
  /** The Evaluation tab is selected; relative times stop ticking while it isn't. */
  active: boolean;
  selected: string | null;
  onSelect: (name: string) => void;
  /** Opens S4 (design §3.4, eval-ui-compare A2). */
  onCompare: () => void;
  /** No /recipes data yet, or no recipe has a latest COMPLETE run. */
  compareDisabled: boolean;
}

/** S1 (design §3): title, refresh line, Compare runs, and the loading / empty / error / list states (spec A4). */
export function RecipesPanel({ recipes, active, selected, onSelect, onCompare, compareDisabled }: Props) {
  const { data, error } = recipes;
  return (
    <section className={panel.panel} aria-labelledby="recipes-title">
      <div className={styles.head}>
        <h2 id="recipes-title" className={panel.heading}>
          Recipes
        </h2>
        {data && error && <RefreshStatus reason={refreshReason(error)} />}
        <Button
          variant="secondary"
          className={styles.compare}
          disabled={compareDisabled}
          aria-describedby={compareDisabled ? COMPARE_HELPER_ID : undefined}
          onClick={onCompare}
        >
          Compare runs
        </Button>
        {compareDisabled && (
          <p id={COMPARE_HELPER_ID} className={styles.helper}>
            No completed runs yet
          </p>
        )}
      </div>
      <div className={styles.body}>
        <RecipesBody recipes={recipes} active={active} selected={selected} onSelect={onSelect} />
      </div>
    </section>
  );
}

function RecipesBody({ recipes, active, selected, onSelect }: Pick<Props, "recipes" | "active" | "selected" | "onSelect">) {
  const { data, error, loading, refresh } = recipes;
  const now = useNow(EVAL_NOW_TICK_MS, active);

  if (!data && error?.kind === "unavailable") {
    return <ServiceUnavailable onRetry={refresh} retrying={loading} />;
  }
  if (!data && error) {
    return (
      <div className={styles.error}>
        <InlineError>Couldn't load recipes.</InlineError>
        <Button variant="secondary" busy={loading} onClick={refresh}>
          Try again
        </Button>
      </div>
    );
  }
  if (!data) {
    return (
      <div className={styles.skeletons} data-testid="recipes-loading">
        {Array.from({ length: SKELETON_ROWS }, (_, i) => (
          <Skeleton key={i} className={styles.skeletonRow} />
        ))}
      </div>
    );
  }
  if (data.recipes.length === 0) {
    return (
      <div className={styles.empty}>
        <p className={styles.emptyTitle}>No recipes configured.</p>
        <p className={styles.emptyHint}>
          Add a recipe under <code>[recipes]</code> in the analytics config and restart analytics.
        </p>
      </div>
    );
  }
  const rows = data.recipes.map((r) => toRecipeRow(r, data.currentGoldenVersion, now));
  return <RecipeList rows={rows} selected={selected} onSelect={onSelect} />;
}
