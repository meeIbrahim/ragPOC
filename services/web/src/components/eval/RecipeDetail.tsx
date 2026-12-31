import type { Recipe, RunListItem } from "../../api/evalTypes";
import { useNow } from "../../hooks/useNow";
import { useRunActions } from "../../hooks/useRunActions";
import { useRunHistory } from "../../hooks/useRunHistory";
import { useRunSelection } from "../../hooks/useRunSelection";
import { useShownRun } from "../../hooks/useShownRun";
import { useShownRunRecovery } from "../../hooks/useShownRunRecovery";
import { useActiveRunChange, useRunTransitions } from "../../hooks/useRunTransitions";
import { refreshReason } from "../../lib/evalErrors";
import { DASH } from "../../lib/format";
import { shortId } from "../../lib/shortId";
import { EVAL_NOW_TICK_MS } from "../../limits";
import { Button } from "../ui/Button";
import { ErrorIcon } from "../ui/icons";
import { InlineError } from "../ui/InlineError";
import { RefreshStatus } from "../ui/RefreshStatus";
import { ServiceUnavailable } from "../ui/ServiceUnavailable";
import { Skeleton } from "../ui/Skeleton";
import { blockingRun, toHistoryRow, withSeed, withShownRun } from "./historyRowModel";
import { RunCard } from "./RunCard";
import { seedDetail, toRunCard } from "./runCardModel";
import { RunHistory } from "./RunHistory";
import panel from "./EvalView.module.css";
import styles from "./RecipeDetail.module.css";

const SKELETON_HISTORY_ROWS = 3;
const HELPER_ID = "run-button-helper";

interface Props {
  recipe: Recipe;
  currentGoldenVersion: string | null;
  /** The Evaluation tab is selected: gates polling and URL writes. */
  active: boolean;
  /** S1's refresh, called after a trigger, a cancel or a run that ends (spec A3, A5, A6). */
  refreshRecipes: () => void;
}

/**
 * S2 (design §4; eval-ui-run-control). Mounted with key = recipe name, so switching recipes drops
 * this recipe's data, seed and in-flight requests (spec A11).
 */
export function RecipeDetail({ recipe, currentGoldenVersion, active, refreshRecipes }: Props) {
  const history = useRunHistory(recipe.name, active);
  const actions = useRunActions(recipe.name, history.refresh, refreshRecipes);
  const items = history.data;
  const seedListed = actions.seed !== null && items?.some((r) => r.id === actions.seed?.id) === true;
  const seed = seedListed ? null : actions.seed;
  const selection = useRunSelection(items, active, seed?.id ?? null);
  const shown = useShownRun(selection.shownId, active);
  const now = useNow(EVAL_NOW_TICK_MS, active);

  useRunTransitions(shown.data, () => {
    history.refresh();
    refreshRecipes();
  });
  useActiveRunChange(recipe.activeRun, history.refresh);
  const notFound = shown.error?.kind === "notFound";
  useShownRunRecovery({
    notFound,
    seed: actions.seed ? { listed: seedListed } : null,
    pinned: selection.pinned,
    clearSeed: actions.clearSeed,
    refreshHistory: history.refresh,
  });

  const merged: RunListItem[] | undefined = items && withShownRun(withSeed(items, seed), shown.data);
  const blocking = merged ? blockingRun(merged, recipe.activeRun) : null;
  const fingerprint = recipe.configured ? recipe.fingerprint : (recipe.latestCompleteRun?.fingerprint ?? null);
  const refreshError = (items && history.error) || (shown.data && shown.error && !notFound ? shown.error : undefined);

  const pin = (id: number) => {
    actions.clearSeed();
    selection.pin(id);
  };

  return (
    <>
      <div className={styles.header}>
        <div className={styles.titleRow}>
          <h2 className={`${panel.heading} ${styles.title}`} dir="auto">
            {recipe.name}
          </h2>
          {recipe.configured && (
            <div className={styles.action}>
              <Button
                variant="primary"
                busy={actions.triggering}
                disabled={actions.triggering || blocking !== null}
                aria-describedby={blocking ? HELPER_ID : undefined}
                onClick={actions.trigger}
              >
                Run evaluation
              </Button>
              {blocking && (
                <p id={HELPER_ID} className={styles.helper}>
                  Run #{blocking.id} is {blocking.queued ? "queued" : "in progress"}
                </p>
              )}
            </div>
          )}
        </div>
        <p className={styles.meta}>Fingerprint {fingerprint ? shortId(fingerprint) : DASH}</p>
        {recipe.reachable === false && (
          <p className={styles.unreachable}>
            <ErrorIcon />
            <span>{recipe.probeError ? `Unreachable: ${recipe.probeError}` : "Unreachable"}</span>
          </p>
        )}
        {refreshError && <RefreshStatus reason={refreshReason(refreshError)} />}
      </div>
      {body()}
    </>
  );

  // A render function, not a nested component: a nested component would remount every render.
  function body() {
    if (!merged) {
      if (history.error?.kind === "unavailable") {
        return <ServiceUnavailable onRetry={history.refresh} retrying={history.loading} />;
      }
      if (history.error) {
        return <Retry message="Couldn't load runs." onRetry={history.refresh} busy={history.loading} />;
      }
      return (
        <div className={styles.loading} data-testid="runs-loading">
          <Skeleton className={styles.skeletonCard} />
          {Array.from({ length: SKELETON_HISTORY_ROWS }, (_, i) => (
            <Skeleton key={i} />
          ))}
        </div>
      );
    }
    if (merged.length === 0) {
      return (
        <p className={styles.empty}>
          No runs yet. A run indexes the eval corpus into this recipe, asks every golden question and scores the answers.
          The first run takes several minutes because it indexes the corpus.
        </p>
      );
    }
    return (
      <>
        {card()}
        <section className={styles.history} aria-labelledby="run-history-title">
          <h3 id="run-history-title" className={styles.historyTitle}>
            History
          </h3>
          <RunHistory rows={merged.map((r) => toHistoryRow(r, selection.shownId, now))} onSelect={pin} />
        </section>
      </>
    );
  }

  function card() {
    const run = shown.data ?? (seed && seed.id === selection.shownId ? seedDetail(seed) : undefined);
    if (run) {
      const runId = run.id;
      return (
        <RunCard
          key={runId ?? "none"}
          card={toRunCard(run, currentGoldenVersion, now)}
          onCancel={runId === null ? undefined : () => actions.cancel(runId)}
          cancelling={actions.cancelling !== null && actions.cancelling === runId}
        />
      );
    }
    if (shown.error && !notFound) {
      return <Retry message={`Couldn't load run #${selection.shownId ?? DASH}.`} onRetry={shown.refresh} busy={shown.loading} />;
    }
    return <Skeleton className={styles.skeletonCard} />;
  }
}

function Retry({ message, onRetry, busy }: { message: string; onRetry: () => void; busy: boolean }) {
  return (
    <div className={styles.error}>
      <InlineError>{message}</InlineError>
      <Button variant="secondary" busy={busy} onClick={onRetry}>
        Try again
      </Button>
    </div>
  );
}
