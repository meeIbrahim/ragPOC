import type { Recipe } from "../../api/evalTypes";
import { shortId } from "../../lib/shortId";
import { formatRelative } from "../../lib/time";

/** Headline k for S1 and S2 (design §3.1). */
const HEADLINE_K = "5";
const DASH = "—";

export const STALE_SCORES_TEXT = "Scores stale · rescored when analytics restarts";

/** One S1 row, ready to render (eval-ui-recipes A3). Every row rule lives here. */
export interface RecipeRowModel {
  name: string;
  configured: boolean;
  /** Null for a configured recipe that wasn't probed (`reachable: null`). */
  reachability: "reachable" | "unreachable" | "not-configured" | null;
  fingerprintShort: string;
  /** Line 2 after the fingerprint: "run #7 · 2 h ago", "run #7" (activity or no time), "No completed runs". */
  runText: string;
  activity: { status: "run-queued" | "running"; label: string } | null;
  /** Line 3 numbers, 3 decimals or "—". Null with no latest run or with stale scores. */
  metrics: { recall5: string; mrr: string } | null;
  staleText: string | null;
  goldenOld: string | null;
  accessibleName: string;
}

function decimals(v: number | null | undefined): string {
  return typeof v === "number" && Number.isFinite(v) ? v.toFixed(3) : DASH;
}

export function toRecipeRow(recipe: Recipe, currentGoldenVersion: string | null, now: number): RecipeRowModel {
  const latest = recipe.latestCompleteRun;
  const active = recipe.activeRun;

  const reachability = !recipe.configured
    ? "not-configured"
    : recipe.reachable === null
      ? null
      : recipe.reachable
        ? "reachable"
        : "unreachable";

  const fingerprint = recipe.configured ? recipe.fingerprint : (latest?.fingerprint ?? null);
  const fingerprintShort = fingerprint ? shortId(fingerprint) : DASH;

  // A non-null active_run is non-terminal on the server, so anything but QUEUED reads as running.
  const activity: RecipeRowModel["activity"] = !active
    ? null
    : active.status === "QUEUED"
      ? { status: "run-queued", label: active.queuePosition === null ? "Queued" : `Queued #${active.queuePosition}` }
      : { status: "running", label: "Running" };

  let runText = "No completed runs";
  if (latest) {
    const finished = latest.finishedAt === null ? NaN : Date.parse(latest.finishedAt);
    const showTime = !activity && Number.isFinite(finished);
    runText = showTime ? `run #${latest.id} · ${formatRelative(now - finished)}` : `run #${latest.id}`;
  }

  const metrics = latest?.metrics
    ? { recall5: decimals(latest.metrics.recallAt[HEADLINE_K]), mrr: decimals(latest.metrics.mrr) }
    : null;
  const staleText = latest && !latest.metrics ? STALE_SCORES_TEXT : null;

  const runGolden = latest?.goldenVersion ?? null;
  const isOld = runGolden !== null && currentGoldenVersion !== null && runGolden !== currentGoldenVersion;
  const goldenShort = runGolden === null ? "" : shortId(runGolden);
  const goldenOld = isOld ? `Golden ${goldenShort} · old` : null;

  const parts: string[] = [recipe.name];
  if (reachability) {
    parts.push(reachability === "not-configured" ? "not configured" : reachability);
  }
  if (active) {
    parts.push(
      active.status === "QUEUED"
        ? active.queuePosition === null
          ? "queued"
          : `queued, position ${active.queuePosition}`
        : `running: ${active.status.toLowerCase()}`,
    );
  }
  parts.push(latest ? `latest run ${latest.id}` : "no completed runs");
  if (metrics) {
    parts.push(`Recall@5 ${metrics.recall5}`, `MRR ${metrics.mrr}`);
  } else if (staleText) {
    parts.push("scores stale");
  }
  if (isOld) {
    parts.push(`golden ${goldenShort}, old`);
  }

  return {
    name: recipe.name,
    configured: recipe.configured,
    reachability,
    fingerprintShort,
    runText,
    activity,
    metrics,
    staleText,
    goldenOld,
    accessibleName: parts.join(", "),
  };
}
