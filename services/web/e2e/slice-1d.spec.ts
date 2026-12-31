import { type Locator, type Page, expect, test } from "@playwright/test";
import { RECIPE_A, RECIPE_B, preflightProblems } from "./support/checks";
import {
  findAnalytics,
  logStep,
  probeRecipes,
  startAnalytics,
  stopAnalytics,
  waitLeftQueued,
  waitRun,
} from "./support/stack";

// Slice 1d acceptance (PRD §11; spec eval-ui-acceptance L1 to L8) against an owner-started
// `make stack-b`. One test, steps in order: state flows from step to step and one failure stops
// the rest. Waits poll the API; assertions read the UI (plan PD4).

// The SPA polls a shown run every 2 s and S1 every 10 s; this covers one S1 poll plus slack.
const UI_CATCHUP_MS = 15_000;
const NON_TERMINAL = "(Queued|Preparing|Collecting|Scoring)";

const escapeRe = (s: string) => s.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");

function recipeOption(page: Page, name: string): Locator {
  // Accessible names start with the recipe name, then reachability and run text.
  return page.getByRole("listbox", { name: "Recipes" }).getByRole("option", { name: new RegExp(`^${escapeRe(name)},`) });
}

const details = (page: Page) => page.getByRole("region", { name: "Recipe details" });
const runHeading = (page: Page) => details(page).locator("#run-card-title");

/** Clicks "Run evaluation" for the selected recipe and returns the new run id (plan PD5). */
async function trigger(page: Page): Promise<number> {
  const [res] = await Promise.all([
    page.waitForResponse((r) => r.request().method() === "POST" && new URL(r.url()).pathname === "/eval/runs"),
    details(page).getByRole("button", { name: "Run evaluation" }).click(),
  ]);
  expect(res.status(), `POST /eval/runs: ${await res.text()}`).toBeLessThan(300);
  return ((await res.json()) as { id: number }).id;
}

async function selectRecipe(page: Page, name: string): Promise<void> {
  await recipeOption(page, name).click();
  await expect(details(page).getByRole("heading", { level: 2, name, exact: true })).toBeVisible();
}

/** L5: the run card of a COMPLETE run shows numeric metrics and run identity. */
async function expectCompleteCard(page: Page, id: number): Promise<void> {
  await expect(runHeading(page)).toHaveText(`Run #${id} · Complete`, { timeout: UI_CATCHUP_MS });
  const grid = details(page).getByTestId("metrics-grid");
  for (const label of ["Recall@5", "MRR"]) {
    const cell = grid.locator("div", { has: page.locator("dt", { hasText: new RegExp(`^${escapeRe(label)}$`) }) });
    await expect(cell.locator("dd"), `${label} on run #${id}`).toHaveText(/^\d+\.\d{3}$/);
  }
  await expect(details(page).getByText(/^Golden \S+ · corpus \S+ · k \d+ · analytics \S+$/)).toBeVisible();
}

// Serial with one worker in playwright.config.ts; describe.serial keeps that if more tests join.
test.describe.serial("slice 1d", () => {
  test("full Evaluation loop, then analytics down", async ({ page, request, baseURL }) => {
    const t0 = Date.now();
    const project = process.env.COMPOSE_PROJECT_NAME;
    let analyticsId = "";
    let aId = 0;
    let bId = 0;

    await test.step("L1 preflight", async () => {
      const recipes = await probeRecipes(request);
      // No docker call when center is down or the project is unknown (edge case 1, PD3).
      const containers = project && recipes.ok ? await findAnalytics(project) : null;
      const problems = preflightProblems({ baseURL: baseURL ?? "", project, recipes, containers });
      if (problems.length > 0) {
        throw new Error(`preflight failed:\n- ${problems.join("\n- ")}`);
      }
      analyticsId = Array.isArray(containers) ? (containers[0]?.id ?? "") : "";
    });

    await test.step("L2 shell", async () => {
      await page.goto("/");
      await expect(page.getByRole("tab", { name: "Ask" })).toHaveAttribute("aria-selected", "true");
      await expect(page.locator("#panel-ask")).toBeVisible();
      await page.getByRole("tab", { name: "Evaluation" }).click();
      await expect(page.locator("#panel-eval")).toBeVisible();
      for (const name of [RECIPE_A, RECIPE_B]) {
        await expect(recipeOption(page, name)).toHaveAccessibleName(new RegExp(`^${escapeRe(name)}, reachable,`));
      }
    });

    await test.step("L3 run A", async () => {
      await selectRecipe(page, RECIPE_A);
      aId = await trigger(page);
      await expect(runHeading(page)).toHaveText(new RegExp(`^Run #${aId} · ${NON_TERMINAL}$`));
      await expect(details(page).getByRole("button", { name: "Run evaluation" })).toBeDisabled();
      logStep(`A run #${aId} triggered`, t0);
    });

    await test.step("L4 queue B", async () => {
      await waitLeftQueued(request, aId);
      await selectRecipe(page, RECIPE_B);
      bId = await trigger(page);
      await expect(runHeading(page)).toHaveText(`Run #${bId} · Queued`);
      await expect(details(page).getByText("Queued, position 1.")).toBeVisible();
      await expect(details(page).getByRole("button", { name: "Cancel" })).toBeVisible();
      logStep(`B run #${bId} queued behind A`, t0);
    });

    await test.step("L5 both complete", async () => {
      await waitRun(request, RECIPE_A, aId);
      logStep(`A run #${aId} COMPLETE`, t0);
      await selectRecipe(page, RECIPE_A);
      await expectCompleteCard(page, aId);

      await waitRun(request, RECIPE_B, bId);
      logStep(`B run #${bId} COMPLETE`, t0);
      await selectRecipe(page, RECIPE_B);
      await expectCompleteCard(page, bId);
    });

    await test.step("L6 question drawer", async () => {
      await selectRecipe(page, RECIPE_A);
      await expectCompleteCard(page, aId);
      // An excluded or errored question has no coverage or ranking; open the first scored one.
      const list = details(page).getByRole("listbox", { name: "Questions" });
      // Anchor on the spoken outcome suffix, so question text containing ", hit" can't match.
      const row = list.getByRole("option", { name: /, (hit|hit at rank \d+|miss at k \d+)$/ }).first();
      const rowId = await row.getAttribute("id");
      await row.click();
      const drawer = page.getByRole("complementary");
      await expect(drawer).toBeVisible();
      await expect(drawer.getByRole("heading", { level: 3 })).toHaveText(new RegExp(` · run #${aId}$`));
      await expect(drawer.getByTestId("drawer-loading")).toHaveCount(0);
      await expect(drawer.getByText("Evidence coverage")).toBeVisible();
      await expect(drawer.locator("article").first()).toBeVisible();
      await page.keyboard.press("Escape");
      await expect(drawer).toHaveCount(0);
      // The list uses aria-activedescendant: DOM focus is on the listbox, not the option.
      await expect(list).toBeFocused();
      await expect(list).toHaveAttribute("aria-activedescendant", rowId ?? "");
    });

    await test.step("L7 compare", async () => {
      await page.getByRole("button", { name: "Compare runs" }).click();
      const s4 = page.getByRole("region", { name: "Compare runs" });
      await expect(s4).toBeVisible();
      const pickerA = s4.getByLabel("A", { exact: true });
      const pickerB = s4.getByLabel("B", { exact: true });
      await expect(pickerA).toBeEnabled();
      await pickerA.selectOption(String(aId));
      await pickerB.selectOption(String(bId));
      await expect(pickerA).toHaveValue(String(aId));
      await expect(pickerB).toHaveValue(String(bId));

      const table = s4.getByRole("table", { name: "Metrics" });
      const refused = s4.getByText("These runs can't be compared");
      await expect(table.or(refused)).toBeVisible({ timeout: UI_CATCHUP_MS });
      if (await refused.isVisible()) {
        // Edge case 8: surface the server's refusal reason.
        const detail = await refused.locator("xpath=../following-sibling::p[1]").textContent();
        throw new Error(`compare of runs #${aId} and #${bId} refused: ${detail ?? "no detail"}`);
      }

      await expect(s4.getByText(/^Golden \S+ · corpus \S+ · k \d+/)).toBeVisible();
      for (const label of ["Recall@5", "MRR"]) {
        const delta = table.getByRole("row", { name: new RegExp(`^${escapeRe(label)}\\b`) }).getByRole("cell").nth(2);
        await expect(delta, `${label} B − A`).toHaveText(/^(?:[+\u2212]?\d[\d.]*|—)$/);
      }
      const mcnemar = s4.getByRole("region", { name: /exact McNemar/ });
      await expect(mcnemar).toBeVisible();
      // Stats line "p = … n = …", or no stats and the server's absent reason as the sentence.
      const firstLine = mcnemar.locator("p").first();
      await expect(firstLine).toHaveText(/^p [=<] \S+\s+n = \d+|^(?!—$)\S.*/);

      const flips = s4.getByRole("region", { name: "Flips" });
      await expect(flips).toBeVisible();
      const flipRow = flips.getByRole("listbox").getByRole("option").first();
      if ((await flipRow.count()) > 0) {
        const qid = (await flipRow.getAttribute("aria-label"))?.split(",")[0] ?? "";
        await flipRow.click();
        const drawer = page.getByRole("complementary");
        await expect(drawer).toBeVisible();
        await expect(drawer.getByRole("heading", { level: 3 })).toHaveText(new RegExp(`^${escapeRe(qid)} · run #(${aId}|${bId})$`));
        await drawer.getByRole("button", { name: "Close", exact: true }).click();
        await expect(drawer).toHaveCount(0);
      } else {
        await expect(flips.getByText(/^No flips at k = \d+/)).toBeVisible();
      }
      await page.screenshot({ path: test.info().outputPath("s4-compare.png"), fullPage: true });

      await s4.getByRole("button", { name: "Close compare" }).click();
      await expect(s4).toHaveCount(0);
    });

    await test.step("L8 analytics down", async () => {
      if (!project || analyticsId === "") {
        throw new Error("no analytics container id from preflight");
      }
      try {
        // Inside try: a docker stop that errors after stopping must still reach the restart.
        await stopAnalytics(analyticsId);
        logStep("analytics stopped", t0);
        await page.goto("/?tab=eval");
        await expect(page.getByRole("region", { name: "Recipes" }).getByText("Evaluation service unavailable")).toBeVisible({
          timeout: UI_CATCHUP_MS,
        });

        const [docs] = await Promise.all([
          page.waitForResponse((r) => r.request().method() === "GET" && new URL(r.url()).pathname === "/documents"),
          page.goto("/"),
        ]);
        expect(docs.status(), "GET /documents with analytics down").toBe(200);
        await expect(page.locator("#panel-ask")).toBeVisible();
      } finally {
        await startAnalytics(request, analyticsId, project);
        logStep("analytics back (/eval/recipes 200)", t0);
      }
    });
  });
});
