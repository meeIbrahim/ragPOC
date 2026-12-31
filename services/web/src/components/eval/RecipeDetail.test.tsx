import { act, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, test, vi } from "vitest";
import type { WireRecipe, WireRunDetail, WireRunListItem } from "../../api/evalTypes";
import { EVAL_HISTORY_RETRY_MS, EVAL_RECIPES_POLL_MS, EVAL_RUN_POLL_MS } from "../../limits";
import {
  EVAL_T0,
  questionsBody,
  recipesBody,
  runsBody,
  wireActiveDetail,
  wireHistoryRecipe,
  wireRecipe,
  wireRunDetail,
  wireRunListItem,
  wireTrigger,
} from "../../test/evalFixtures";
import { fakeFetch, json, type FetchCall } from "../../test/fakeFetch";
import { setVisibility } from "../../test/fixtures";
import { LiveRegionProvider } from "../ui/LiveRegion";
import { ToastProvider } from "../ui/Toast";
import { EvalView } from "./EvalView";

// S2 (eval-ui-run-control): spec tests S1–S10, X1–X5, A1. Routes are keyed "METHOD url"; a test
// swaps a route's reply to move the server along.

type Reply = () => Response | Promise<Response>;

let routes: Record<string, Reply>;
let calls: FetchCall[];

const RUNS_A = "GET /eval/runs?recipe=recipe-a";
const RECIPES = "GET /eval/recipes";

const recipes = (list: WireRecipe[], current: string | null = "v1"): Reply => () => json(200, recipesBody(list, current));
const runs = (list: WireRunListItem[]): Reply => () => json(200, runsBody(list));
const run = (d: WireRunDetail): Reply => () => json(200, d);
const status = (code: number, detail?: string): Reply => () => json(code, detail === undefined ? {} : { detail });
const pending: Reply = () => new Promise<Response>(() => {});
const questions: Reply = () => json(200, questionsBody([]));

/** A reply the test resolves later. */
function deferred() {
  let resolve: (r: Response) => void = () => {};
  const reply: Reply = () =>
    new Promise<Response>((r) => {
      resolve = r;
    });
  return { reply, resolve: (r: Response) => resolve(r) };
}

const A = wireRecipe();
const ITEM7 = wireRunListItem();
const ITEM5 = wireRunListItem({ id: 5, status: "FAILED", failure_reason: "recipe unreachable", headline_metrics: null });
const QUEUED9 = wireRunListItem({
  id: 9,
  status: "QUEUED",
  queue_position: 1,
  headline_metrics: null,
  finished_at: null,
  created_at: "2026-12-30T09:59:00Z",
});
const PREPARING9 = wireRunListItem({ ...QUEUED9, status: "PREPARING", queue_position: null });

async function tick(ms = 0) {
  await act(async () => {
    await vi.advanceTimersByTimeAsync(ms);
  });
}

function ui(active: boolean) {
  return (
    <LiveRegionProvider>
      <ToastProvider>
        <EvalView active={active} />
      </ToastProvider>
    </LiveRegionProvider>
  );
}

async function setup(search = "?tab=eval", active = true) {
  history.replaceState(null, "", `/${search}`);
  const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime });
  const view = render(ui(active));
  await tick();
  return { user, view };
}

const detail = () => screen.getByRole("region", { name: "Recipe details" });
const count = (key: string) => calls.filter((c) => `${c.method} ${c.url}` === key).length;
const runParam = () => new URLSearchParams(location.search).get("run");
const live = () => document.querySelector('[aria-live="polite"]')?.textContent ?? "";
const runButton = () => within(detail()).getByRole("button", { name: "Run evaluation" });
const cardHeading = () => within(detail()).getByRole("heading", { level: 3, name: /^Run #/ });

beforeEach(() => {
  vi.useFakeTimers();
  vi.setSystemTime(EVAL_T0);
  setVisibility("visible");
  routes = {
    [RECIPES]: recipes([A]),
    [RUNS_A]: runs([ITEM7]),
    "GET /eval/runs/7": run(wireRunDetail()),
  };
  calls = fakeFetch((call) => {
    // Shown COMPLETE runs load their questions (eval-ui-questions PD15); these tests don't look at them.
    const reply = routes[`${call.method} ${call.url}`] ?? (/^\/eval\/runs\/\d+\/questions$/.test(call.url) ? questions : undefined);
    if (!reply) {
      throw new Error(`unexpected ${call.method} ${call.url}`);
    }
    return reply();
  }).calls;
});
afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
  history.replaceState(null, "", "/");
});

describe("S panel states, shown run and URL", () => {
  test("S1 history pending: skeleton card and three rows; empty history: the no-runs copy and an enabled button", async () => {
    routes[RUNS_A] = pending;
    const { view } = await setup();
    expect(within(detail()).getByRole("heading", { level: 2, name: "recipe-a" })).toBeInTheDocument();
    expect(within(detail()).getByTestId("runs-loading").children).toHaveLength(4);
    view.unmount();

    routes[RUNS_A] = runs([]);
    await setup();
    expect(within(detail()).getByText(/^No runs yet\. A run indexes the eval corpus/)).toBeInTheDocument();
    expect(runButton()).toBeEnabled();
    expect(within(detail()).queryByRole("listbox", { name: "Runs" })).toBeNull();
  });

  test("S2 with no pin the newest run is fetched and shown, and no run param is written", async () => {
    await setup();
    expect(count("GET /eval/runs/7")).toBe(1);
    expect(cardHeading()).toHaveTextContent("Run #7 · Complete");
    expect(within(detail()).getByTestId("metrics-grid")).toBeInTheDocument();
    expect(runParam()).toBeNull();
  });

  test("S3 a listed pin is shown; an unlisted pin, or one that 404s, falls back to the newest silently", async () => {
    routes[RUNS_A] = runs([ITEM7, ITEM5]);
    routes["GET /eval/runs/5"] = run(wireRunDetail({ id: 5, status: "FAILED", failure_reason: "recipe unreachable", metrics: null }));
    const first = await setup("?tab=eval&recipe=recipe-a&run=5");
    expect(cardHeading()).toHaveTextContent("Run #5 · Failed");
    expect(screen.getByRole("option", { name: /^Run 5/ })).toHaveAttribute("aria-selected", "true");
    expect(runParam()).toBe("5");
    first.view.unmount();

    const length = history.length;
    const second = await setup("?tab=eval&recipe=recipe-a&run=99");
    expect(runParam()).toBeNull();
    expect(history.length, "by replace").toBe(length);
    expect(cardHeading()).toHaveTextContent("Run #7");
    second.view.unmount();

    routes["GET /eval/runs/5"] = status(404, "run 5 not found");
    await setup("?tab=eval&recipe=recipe-a&run=5");
    await tick();
    expect(runParam()).toBeNull();
    expect(cardHeading()).toHaveTextContent("Run #7");
  });

  test("S4 clicking an older row pins it by replace; clicking the newest row unpins", async () => {
    routes[RUNS_A] = runs([ITEM7, ITEM5]);
    routes["GET /eval/runs/5"] = run(wireRunDetail({ id: 5, status: "FAILED", failure_reason: "recipe unreachable", metrics: null }));
    const { user } = await setup();
    const length = history.length;
    await user.click(screen.getByRole("option", { name: /^Run 5/ }));
    await tick();
    expect(runParam()).toBe("5");
    expect(history.length).toBe(length);
    expect(cardHeading()).toHaveTextContent("Run #5");
    await user.click(screen.getByRole("option", { name: /^Run 7/ }));
    await tick();
    expect(runParam()).toBeNull();
    expect(cardHeading()).toHaveTextContent("Run #7");
  });

  test("S5 a non-terminal run polls every 2 s; reaching COMPLETE stops polling and refetches history and S1 once", async () => {
    routes[RUNS_A] = runs([PREPARING9, ITEM7]);
    routes["GET /eval/runs/9"] = run(wireActiveDetail({ progress: { indexed: 9, total: 14 } }));
    await setup();
    expect(cardHeading()).toHaveTextContent("Run #9 · Preparing");
    expect(within(detail()).getByRole("progressbar")).toHaveAttribute("aria-valuetext", "9 of 14 documents indexed");
    expect(count("GET /eval/runs/9")).toBe(1);
    await tick(EVAL_RUN_POLL_MS);
    expect(count("GET /eval/runs/9")).toBe(2);

    const runsBefore = count(RUNS_A);
    const recipesBefore = count(RECIPES);
    routes["GET /eval/runs/9"] = run(wireRunDetail({ id: 9 }));
    routes[RUNS_A] = runs([wireRunListItem({ id: 9 }), ITEM7]);
    await tick(EVAL_RUN_POLL_MS);
    expect(cardHeading()).toHaveTextContent("Run #9 · Complete");
    expect(within(detail()).getByTestId("metrics-grid")).toBeInTheDocument();
    expect(count(RUNS_A) - runsBefore).toBe(1);
    expect(count(RECIPES) - recipesBefore).toBe(1);
    const polls = count("GET /eval/runs/9");
    await tick(EVAL_RUN_POLL_MS * 3);
    expect(count("GET /eval/runs/9"), "terminal: no more polls").toBe(polls);
  });

  test("S6 no run polling on the Ask tab; back on Evaluation a non-terminal run is fetched at once", async () => {
    routes[RUNS_A] = runs([PREPARING9, ITEM7]);
    routes["GET /eval/runs/9"] = run(wireActiveDetail());
    const { view } = await setup();
    const before = count("GET /eval/runs/9");
    view.rerender(ui(false));
    await tick(EVAL_RUN_POLL_MS * 5);
    expect(count("GET /eval/runs/9")).toBe(before);
    view.rerender(ui(true));
    await tick();
    expect(count("GET /eval/runs/9")).toBe(before + 1);
  });

  test("S7 a change in S1's active_run refetches history once; unpinned the card moves to the new run, pinned it stays", async () => {
    routes["GET /eval/runs/9"] = run(wireActiveDetail());
    const first = await setup();
    const before = count(RUNS_A);
    await tick(EVAL_RECIPES_POLL_MS);
    expect(count(RUNS_A), "unchanged active_run: no refetch").toBe(before);

    routes[RECIPES] = recipes([wireRecipe({ active_run: { id: 9, status: "PREPARING", queue_position: null } })]);
    routes[RUNS_A] = runs([PREPARING9, ITEM7]);
    await tick(EVAL_RECIPES_POLL_MS);
    expect(count(RUNS_A) - before).toBe(1);
    expect(cardHeading()).toHaveTextContent("Run #9 · Preparing");
    first.view.unmount();

    routes[RECIPES] = recipes([A]);
    routes[RUNS_A] = runs([ITEM7, ITEM5]);
    routes["GET /eval/runs/5"] = run(wireRunDetail({ id: 5, status: "FAILED", metrics: null }));
    await setup("?tab=eval&recipe=recipe-a&run=5");
    routes[RECIPES] = recipes([wireRecipe({ active_run: { id: 9, status: "PREPARING", queue_position: null } })]);
    routes[RUNS_A] = runs([PREPARING9, ITEM7, ITEM5]);
    await tick(EVAL_RECIPES_POLL_MS);
    expect(cardHeading()).toHaveTextContent("Run #5");
    expect(screen.getByRole("option", { name: /^Run 9, running: preparing/ })).toBeInTheDocument();
  });

  test("S8 a history-only recipe has no Run evaluation button; an unreachable one shows the probe error", async () => {
    const OLD = wireHistoryRecipe();
    routes[RECIPES] = recipes([A, OLD]);
    routes["GET /eval/runs?recipe=recipe-old"] = runs([wireRunListItem({ id: 2, recipe: "recipe-old" })]);
    routes["GET /eval/runs/2"] = run(wireRunDetail({ id: 2, recipe: "recipe-old" }));
    const first = await setup("?tab=eval&recipe=recipe-old");
    expect(within(detail()).getByRole("heading", { level: 2, name: "recipe-old" })).toBeInTheDocument();
    expect(within(detail()).queryByRole("button", { name: "Run evaluation" })).toBeNull();
    expect(within(detail()).getByText("Fingerprint 1a2b3c4d")).toBeInTheDocument();
    first.view.unmount();

    routes[RECIPES] = recipes([wireRecipe({ reachable: false, probe_error: "connection refused (recipe-a)" })]);
    await setup();
    expect(within(detail()).getByText("Unreachable: connection refused (recipe-a)")).toBeInTheDocument();
    expect(runButton()).toBeEnabled();
  });

  test("S9 load errors: history 503 and 500, run 500, and a failed poll after data", async () => {
    routes[RUNS_A] = status(503, "evaluation service unavailable");
    let v = await setup();
    expect(within(detail()).getByText("Evaluation service unavailable")).toBeInTheDocument();
    v.view.unmount();

    routes[RUNS_A] = status(500, "boom");
    v = await setup();
    expect(within(detail()).getByRole("alert")).toHaveTextContent("Couldn't load runs.");
    routes[RUNS_A] = runs([ITEM7]);
    await v.user.click(within(detail()).getByRole("button", { name: "Try again" }));
    await tick();
    expect(cardHeading()).toHaveTextContent("Run #7");
    v.view.unmount();

    routes["GET /eval/runs/7"] = status(500, "boom");
    v = await setup();
    expect(within(detail()).getByRole("alert")).toHaveTextContent("Couldn't load run #7.");
    expect(within(detail()).getByRole("listbox", { name: "Runs" })).toBeInTheDocument();
    v.view.unmount();

    routes[RUNS_A] = runs([PREPARING9, ITEM7]);
    routes["GET /eval/runs/9"] = run(wireActiveDetail());
    await setup();
    routes["GET /eval/runs/9"] = status(503, "evaluation service unavailable");
    await tick(EVAL_RUN_POLL_MS);
    expect(within(detail()).getByText("Can't refresh · evaluation service unavailable")).toBeInTheDocument();
    expect(cardHeading()).toHaveTextContent("Run #9 · Preparing");
    routes["GET /eval/runs/9"] = run(wireActiveDetail());
    await tick(EVAL_RUN_POLL_MS);
    expect(within(detail()).queryByText(/^Can't refresh/)).toBeNull();
  });

  test("S9b a failed history refetch after data retries every EVAL_HISTORY_RETRY_MS; success clears the line (review round 1)", async () => {
    routes[RUNS_A] = runs([PREPARING9, ITEM7]);
    routes["GET /eval/runs/9"] = run(wireActiveDetail());
    await setup();
    routes[RUNS_A] = status(500, "boom");
    routes["GET /eval/runs/9"] = run(wireRunDetail({ id: 9 }));
    await tick(EVAL_RUN_POLL_MS);
    expect(within(detail()).getByText("Can't refresh · retrying")).toBeInTheDocument();
    const before = count(RUNS_A);
    routes[RUNS_A] = runs([wireRunListItem({ id: 9 }), ITEM7]);
    await tick(EVAL_HISTORY_RETRY_MS);
    expect(count(RUNS_A) - before).toBe(1);
    expect(within(detail()).queryByText(/^Can't refresh/)).toBeNull();
    expect(screen.getByRole("option", { name: /^Run 9, complete/ })).toBeInTheDocument();
  });

  test("S10 switching recipe removes the pin and never shows the old recipe's card", async () => {
    const B = wireRecipe({ name: "recipe-b", latest_complete_run: null });
    routes[RECIPES] = recipes([A, B]);
    routes[RUNS_A] = runs([ITEM7, ITEM5]);
    routes["GET /eval/runs/5"] = run(wireRunDetail({ id: 5, status: "FAILED", metrics: null }));
    routes["GET /eval/runs?recipe=recipe-b"] = pending;
    const { user } = await setup("?tab=eval&recipe=recipe-a&run=5");
    expect(cardHeading()).toHaveTextContent("Run #5");
    await user.click(screen.getByRole("option", { name: /^recipe-b/ }));
    await tick();
    expect(runParam()).toBeNull();
    expect(within(detail()).getByRole("heading", { level: 2, name: "recipe-b" })).toBeInTheDocument();
    expect(within(detail()).getByTestId("runs-loading")).toBeInTheDocument();
    expect(within(detail()).queryByRole("heading", { level: 3, name: /^Run #/ })).toBeNull();
  });
});

describe("X Run evaluation and Cancel", () => {
  test("X1 trigger: busy, then the returned run shows before the history refetch lands; pin removed, S1 refreshed, no toast", async () => {
    routes[RUNS_A] = runs([ITEM7, ITEM5]);
    routes["GET /eval/runs/5"] = run(wireRunDetail({ id: 5, status: "FAILED", metrics: null }));
    routes["GET /eval/runs/9"] = run(wireActiveDetail({ status: "QUEUED", queue_position: 1 }));
    const post = deferred();
    routes["POST /eval/runs"] = post.reply;
    const { user } = await setup("?tab=eval&recipe=recipe-a&run=5");

    await user.click(runButton());
    expect(runButton()).toHaveAttribute("aria-busy", "true");
    expect(runButton()).toBeDisabled();
    expect(calls.find((c) => c.method === "POST")?.body).toEqual({ recipe: "recipe-a" });

    routes[RUNS_A] = pending;
    const recipesBefore = count(RECIPES);
    post.resolve(json(202, wireTrigger()));
    await tick();
    expect(cardHeading()).toHaveTextContent("Run #9 · Queued");
    expect(within(detail()).getByText("Queued, position 1.")).toBeInTheDocument();
    expect(screen.getByRole("option", { name: /^Run 9, queued/ })).toHaveAttribute("aria-selected", "true");
    expect(runParam()).toBeNull();
    expect(count(RECIPES) - recipesBefore).toBe(1);
    expect(screen.queryByText(/^Already queued/)).toBeNull();
    expect(screen.queryByRole("alert")).toBeNull();
  });

  test("X2 created: false shows the already-queued toast", async () => {
    routes["GET /eval/runs/9"] = run(wireActiveDetail({ status: "QUEUED", queue_position: 1 }));
    routes["POST /eval/runs"] = () => json(202, wireTrigger({ created: false }));
    const { user } = await setup();
    await user.click(runButton());
    await tick();
    expect(screen.getByText("Already queued as run #9.")).toBeInTheDocument();
  });

  test.each([
    [409, "golden set invalid: drafts file holds 2 items", "golden set invalid: drafts file holds 2 items"],
    [503, "evaluation service unavailable", "Couldn't reach the evaluation service. Try again."],
    [500, undefined, "Couldn't start the run. Try again."],
  ])("X3 POST %s: error toast %s → %s, button enabled again", async (code, body, text) => {
    routes["POST /eval/runs"] = status(code, body);
    const { user } = await setup();
    await user.click(runButton());
    await tick();
    expect(screen.getByRole("alert")).toHaveTextContent(text);
    expect(runButton()).toBeEnabled();
    expect(runButton()).not.toHaveAttribute("aria-busy");
  });

  test("X3 POST 404 also refreshes S1", async () => {
    routes["POST /eval/runs"] = status(404, "recipe not configured: recipe-a");
    const { user } = await setup();
    const before = count(RECIPES);
    await user.click(runButton());
    await tick();
    expect(screen.getByRole("alert")).toHaveTextContent("recipe not configured: recipe-a");
    expect(count(RECIPES) - before).toBe(1);
  });

  test("X4 disabled with a helper while this recipe has a queued or active run; enabled for another recipe's run", async () => {
    routes[RUNS_A] = runs([QUEUED9, ITEM7]);
    routes["GET /eval/runs/9"] = run(wireActiveDetail({ status: "QUEUED", queue_position: 1 }));
    let v = await setup();
    expect(runButton()).toBeDisabled();
    expect(runButton()).toHaveAccessibleDescription("Run #9 is queued");
    v.view.unmount();

    routes[RECIPES] = recipes([wireRecipe({ active_run: { id: 10, status: "COLLECTING", queue_position: null } })]);
    routes[RUNS_A] = runs([ITEM7]);
    v = await setup();
    expect(runButton()).toBeDisabled();
    expect(runButton()).toHaveAccessibleDescription("Run #10 is in progress");
    v.view.unmount();

    const B = wireRecipe({ name: "recipe-b", active_run: { id: 11, status: "PREPARING", queue_position: null } });
    routes[RECIPES] = recipes([A, B]);
    await setup();
    expect(runButton()).toBeEnabled();
    expect(runButton()).not.toHaveAttribute("aria-describedby");
  });

  test("X6 a trigger that resolves after a recipe switch toasts and refreshes S1 but leaves the new recipe alone (edge case 16)", async () => {
    const B = wireRecipe({ name: "recipe-b", latest_complete_run: null });
    routes[RECIPES] = recipes([A, B]);
    routes["GET /eval/runs?recipe=recipe-b"] = runs([wireRunListItem({ id: 4, recipe: "recipe-b" })]);
    routes["GET /eval/runs/4"] = run(wireRunDetail({ id: 4, recipe: "recipe-b" }));
    const post = deferred();
    routes["POST /eval/runs"] = post.reply;
    const { user } = await setup();
    await user.click(runButton());
    await user.click(screen.getByRole("option", { name: /^recipe-b/ }));
    await tick();
    const recipesBefore = count(RECIPES);
    const runsB = count("GET /eval/runs?recipe=recipe-b");
    post.resolve(json(202, wireTrigger({ created: false })));
    await tick();
    expect(screen.getByText("Already queued as run #9.")).toBeInTheDocument();
    expect(count(RECIPES) - recipesBefore).toBe(1);
    expect(count("GET /eval/runs?recipe=recipe-b")).toBe(runsB);
    expect(cardHeading()).toHaveTextContent("Run #4");
    expect(count("GET /eval/runs/9")).toBe(0);
  });

  test("X7 a seed history has listed is dropped: if a later history loses the run, no ghost card comes back (review round 1)", async () => {
    routes[RUNS_A] = runs([]);
    routes["GET /eval/runs/9"] = run(wireActiveDetail({ status: "QUEUED", queue_position: 1 }));
    routes["POST /eval/runs"] = () => json(202, wireTrigger());
    const { user } = await setup();
    routes[RUNS_A] = runs([QUEUED9]);
    await user.click(runButton());
    await tick();
    expect(cardHeading()).toHaveTextContent("Run #9 · Queued");

    // Cancelled elsewhere: S1's active_run changes and the refetched history no longer lists run 9.
    routes[RECIPES] = recipes([wireRecipe({ active_run: { id: 9, status: "QUEUED", queue_position: 1 } })]);
    await tick(EVAL_RECIPES_POLL_MS);
    routes[RECIPES] = recipes([A]);
    routes[RUNS_A] = runs([ITEM7]);
    routes["GET /eval/runs/9"] = status(404, "run 9 not found");
    await tick(EVAL_RECIPES_POLL_MS);
    expect(cardHeading()).toHaveTextContent("Run #7 · Complete");
    expect(screen.queryByRole("option", { name: /^Run 9/ })).toBeNull();
  });

  test("X5 cancel succeeds: toast, history refetch, newest remaining run shown", async () => {
    routes[RUNS_A] = runs([QUEUED9, ITEM7]);
    routes["GET /eval/runs/9"] = run(wireActiveDetail({ status: "QUEUED", queue_position: 1 }));
    const post = deferred();
    routes["POST /eval/runs/9/cancel"] = post.reply;
    const { user } = await setup();
    await user.click(within(detail()).getByRole("button", { name: "Cancel" }));
    expect(within(detail()).getByRole("button", { name: "Cancel" })).toHaveAttribute("aria-busy", "true");
    routes[RUNS_A] = runs([ITEM7]);
    routes["GET /eval/runs/9"] = status(404, "run 9 not found");
    post.resolve(json(200, { id: 9, cancelled: true }));
    await tick();
    expect(screen.getByText("Run #9 cancelled.")).toBeInTheDocument();
    expect(cardHeading()).toHaveTextContent("Run #7 · Complete");
    expect(screen.queryByRole("option", { name: /^Run 9/ })).toBeNull();
  });

  test("X5 cancel 409: info toast and polling continues; 404: error toast and history refetch", async () => {
    routes[RUNS_A] = runs([QUEUED9, ITEM7]);
    routes["GET /eval/runs/9"] = run(wireActiveDetail({ status: "QUEUED", queue_position: 1 }));
    routes["POST /eval/runs/9/cancel"] = status(409, "run 9 is PREPARING; only QUEUED runs can be cancelled");
    const { user, view } = await setup();
    routes["GET /eval/runs/9"] = run(wireActiveDetail());
    await user.click(within(detail()).getByRole("button", { name: "Cancel" }));
    await tick();
    expect(screen.getByText("Run #9 already started and can't be cancelled.")).toBeInTheDocument();
    await tick(EVAL_RUN_POLL_MS);
    expect(cardHeading()).toHaveTextContent("Run #9 · Preparing");
    view.unmount();

    routes["GET /eval/runs/9"] = run(wireActiveDetail({ status: "QUEUED", queue_position: 1 }));
    routes["POST /eval/runs/9/cancel"] = status(404, "run 9 not found");
    const second = await setup();
    const before = count(RUNS_A);
    await second.user.click(within(detail()).getByRole("button", { name: "Cancel" }));
    await tick();
    expect(screen.getByRole("alert")).toHaveTextContent("run 9 not found");
    expect(count(RUNS_A) - before).toBe(1);
  });
});

describe("A announcements", () => {
  test("A1 polled status changes are announced once each; first load announces nothing", async () => {
    routes[RUNS_A] = runs([PREPARING9, ITEM7]);
    routes["GET /eval/runs/9"] = run(wireActiveDetail());
    await setup();
    expect(live()).toBe("");
    routes["GET /eval/runs/9"] = run(wireActiveDetail({ status: "COLLECTING" }));
    await tick(EVAL_RUN_POLL_MS);
    expect(live()).toBe("Run 9 is collecting");
    await tick(EVAL_RUN_POLL_MS);
    expect(live(), "same status: unchanged").toBe("Run 9 is collecting");
    routes["GET /eval/runs/9"] = run(wireRunDetail({ id: 9 }));
    routes[RUNS_A] = runs([wireRunListItem({ id: 9 }), ITEM7]);
    await tick(EVAL_RUN_POLL_MS);
    expect(live()).toBe("Run 9 completed: Recall@5 0.857");
  });
});
