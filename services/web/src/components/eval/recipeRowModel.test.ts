import { describe, expect, test } from "vitest";
import { fromRecipes, type WireRecipe } from "../../api/evalTypes";
import { EVAL_T0, recipesBody, wireHistoryRecipe, wireLatest, wireMetrics, wireRecipe } from "../../test/evalFixtures";
import { toRecipeRow } from "./recipeRowModel";

function row(wire: WireRecipe, current: string | null = "v1") {
  const view = fromRecipes(recipesBody([wire], current));
  const [recipe] = view.recipes;
  if (!recipe) {
    throw new Error("fixture has no recipe");
  }
  return toRecipeRow(recipe, view.currentGoldenVersion, EVAL_T0);
}

describe("toRecipeRow (eval-ui-recipes A3)", () => {
  test("R1 reachable with a current COMPLETE run; accessible name as design §3.1", () => {
    const r = row(wireRecipe());
    expect(r.name).toBe("recipe-a");
    expect(r.reachability).toBe("reachable");
    expect(r.fingerprintShort).toBe("c988179f");
    expect(r.runText).toBe("run #7 · 2 h ago");
    expect(r.metrics).toEqual({ recall5: "0.857", mrr: "0.617" });
    expect(r.staleText).toBeNull();
    expect(r.activity).toBeNull();
    expect(r.accessibleName).toBe("recipe-a, reachable, latest run 7, Recall@5 0.857, MRR 0.617");

    const busy = row(wireRecipe({ active_run: { id: 9, status: "PREPARING", queue_position: null } }));
    expect(busy.accessibleName).toBe("recipe-a, reachable, running: preparing, latest run 7, Recall@5 0.857, MRR 0.617");
  });

  test("R2 never run", () => {
    const r = row(wireRecipe({ latest_complete_run: null }));
    expect(r.runText).toBe("No completed runs");
    expect(r.metrics).toBeNull();
    expect(r.staleText).toBeNull();
    expect(r.accessibleName).toBe("recipe-a, reachable, no completed runs");
  });

  test("R3 unreachable with no fingerprint", () => {
    const r = row(wireRecipe({ reachable: false, fingerprint: null, probe_error: "recipe-a: connection refused" }));
    expect(r.reachability).toBe("unreachable");
    expect(r.fingerprintShort).toBe("—");
    expect(r.accessibleName.startsWith("recipe-a, unreachable,")).toBe(true);
    expect(r.accessibleName, "the probe error is S2's, not S1's").not.toContain("refused");
  });

  test("R3b configured with reachable null shows no reachability", () => {
    const r = row(wireRecipe({ reachable: null }));
    expect(r.reachability).toBeNull();
    expect(r.accessibleName).toBe("recipe-a, latest run 7, Recall@5 0.857, MRR 0.617");
  });

  test("R4 history-only: not configured, fingerprint from the latest run", () => {
    const r = row(wireHistoryRecipe(), "v0");
    expect(r.configured).toBe(false);
    expect(r.reachability).toBe("not-configured");
    expect(r.fingerprintShort).toBe("1a2b3c4d");
    expect(r.accessibleName.startsWith("recipe-old, not configured, latest run 2")).toBe(true);
  });

  test("R5 activity: queued with and without position, running, unknown status", () => {
    const queued = row(wireRecipe({ active_run: { id: 9, status: "QUEUED", queue_position: 2 } }));
    expect(queued.activity).toEqual({ status: "run-queued", label: "Queued #2" });
    expect(queued.runText, "the badge replaces the relative time").toBe("run #7");
    expect(queued.accessibleName).toContain("reachable, queued, position 2, latest run 7");

    const noPos = row(wireRecipe({ active_run: { id: 9, status: "QUEUED", queue_position: null } }));
    expect(noPos.activity).toEqual({ status: "run-queued", label: "Queued" });
    expect(noPos.accessibleName).toContain(", queued, latest run 7");

    const collecting = row(wireRecipe({ active_run: { id: 9, status: "COLLECTING", queue_position: null } }));
    expect(collecting.activity).toEqual({ status: "running", label: "Running" });
    expect(collecting.accessibleName).toContain("running: collecting");

    const bogus = row(wireRecipe({ active_run: { id: 9, status: "BOGUS", queue_position: null } }));
    expect(bogus.activity?.status).toBe("running");
    expect(bogus.accessibleName).toContain("running: failed");

    const neverRun = row(wireRecipe({ latest_complete_run: null, active_run: { id: 1, status: "PREPARING", queue_position: null } }));
    expect(neverRun.runText).toBe("No completed runs");
  });

  test("R6 old golden version only when both versions are known and differ", () => {
    const old = row(wireRecipe({ latest_complete_run: wireLatest({ golden_version: "v0" }) }), "v1");
    expect(old.goldenOld).toBe("Golden v0 · old");
    expect(old.accessibleName.endsWith("golden v0, old")).toBe(true);
    expect(row(wireRecipe(), "v1").goldenOld).toBeNull();
    expect(row(wireRecipe({ latest_complete_run: wireLatest({ golden_version: "v0" }) }), null).goldenOld).toBeNull();
    // Live golden versions are 64-char hashes; the badge never truncates, so it shows 8 chars.
    const hashOld = "0123456789abcdef".repeat(4);
    const hashNow = "8aee0f40".padEnd(64, "0");
    const live = row(wireRecipe({ latest_complete_run: wireLatest({ golden_version: hashOld }) }), hashNow);
    expect(live.goldenOld).toBe("Golden 01234567 · old");
    expect(live.accessibleName.endsWith("golden 01234567, old")).toBe(true);
  });

  test("R7 stale scores, k < 5 and null MRR", () => {
    const stale = row(wireRecipe({ latest_complete_run: wireLatest({ metrics_status: "stale", metrics: null }) }));
    expect(stale.metrics).toBeNull();
    expect(stale.staleText).toBe("Scores stale · rescored when analytics restarts");
    expect(stale.accessibleName).toBe("recipe-a, reachable, latest run 7, scores stale");

    const k3 = row(wireRecipe({ latest_complete_run: wireLatest({ k: 3, metrics: wireMetrics({ recall_at: { "1": 0.5, "3": 0.7 } }) }) }));
    expect(k3.metrics).toEqual({ recall5: "—", mrr: "0.617" });
    expect(k3.accessibleName).toContain("Recall@5 —, MRR 0.617");

    const noMrr = row(wireRecipe({ latest_complete_run: wireLatest({ metrics: wireMetrics({ mrr: null }) }) }));
    expect(noMrr.metrics?.mrr).toBe("—");
  });

  test("R8 finished_at null drops the relative time", () => {
    const r = row(wireRecipe({ latest_complete_run: wireLatest({ finished_at: null }) }));
    expect(r.runText).toBe("run #7");
  });
});
