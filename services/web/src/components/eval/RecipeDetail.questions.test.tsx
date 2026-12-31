import { act, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, test, vi } from "vitest";
import type { WireQuestion, WireQuestions, WireRecipe, WireRunDetail, WireRunListItem } from "../../api/evalTypes";
import { EVAL_RECIPES_POLL_MS, EVAL_RUN_POLL_MS } from "../../limits";
import {
  EVAL_T0,
  questionsBody,
  recipesBody,
  runsBody,
  wireActiveDetail,
  wireContext,
  wireMissQuestion,
  wireQuestion,
  wireRecipe,
  wireRunDetail,
  wireRunListItem,
} from "../../test/evalFixtures";
import { fakeFetch, json, type FetchCall } from "../../test/fakeFetch";
import { setVisibility } from "../../test/fixtures";
import { LiveRegionProvider } from "../ui/LiveRegion";
import { ToastProvider } from "../ui/Toast";
import { EvalView } from "./EvalView";

// S2 Questions section and S3 drawer wiring (eval-ui-questions): spec L1–L7, W1, W4, W5, W7, W8.

type Reply = () => Response | Promise<Response>;

let routes: Record<string, Reply>;
let calls: FetchCall[];

const RECIPES = "GET /eval/recipes";
const RUNS_A = "GET /eval/runs?recipe=recipe-a";
const Q7 = "GET /eval/runs/7/questions";

const json200 = (body: unknown): Reply => () => json(200, body);
const recipes = (list: WireRecipe[]) => json200(recipesBody(list));
const runs = (list: WireRunListItem[]) => json200(runsBody(list));
const run = (d: WireRunDetail) => json200(d);
const questions = (qs: WireQuestion[], over: Partial<WireQuestions> = {}) => json200(questionsBody(qs, over));
const pending: Reply = () => new Promise<Response>(() => {});

function deferred() {
  let resolve: (r: Response) => void = () => {};
  const reply: Reply = () =>
    new Promise<Response>((r) => {
      resolve = r;
    });
  return { reply, resolve: (r: Response) => resolve(r) };
}

const EXCLUDED = wireQuestion({ id: "q-0019", question: "What is the boiling point of mercury on Mars?", excluded: true, scores: null, contexts: [wireContext({ matched_spans: null })] });
const ERRORED = wireQuestion({ id: "q-0020", question: "How many replicas does a Deployment keep?", error: "deadline exceeded", contexts: null, scores: null, excluded: null });
const ALL = [wireQuestion(), wireMissQuestion(), EXCLUDED];
/** Run 6 scored only up to k = 5. */
const UP_TO_5 = [wireQuestion({ scores: { hit: { "1": true, "3": true, "5": true }, coverage: { "1": 1, "3": 1, "5": 1 }, rr: 1, first_hit_rank: 1 } })];

const ITEM7 = wireRunListItem();
const ITEM6 = wireRunListItem({ id: 6, finished_at: "2026-12-30T06:00:00Z" });

async function tick(ms = 0) {
  await act(async () => {
    await vi.advanceTimersByTimeAsync(ms);
  });
}

const ui = (active: boolean) => (
  <LiveRegionProvider>
    <ToastProvider>
      <EvalView active={active} />
    </ToastProvider>
  </LiveRegionProvider>
);

async function setup(search = "?tab=eval") {
  history.replaceState(null, "", `/${search}`);
  const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime });
  const view = render(ui(true));
  await tick();
  return { user, view };
}

const detail = () => screen.getByRole("region", { name: "Recipe details" });
const count = (key: string) => calls.filter((c) => `${c.method} ${c.url}` === key).length;
const qParam = () => new URLSearchParams(location.search).get("q");
const list = () => within(detail()).getByRole("listbox", { name: "Questions" });
const row = (id: string) => within(list()).getByRole("option", { name: new RegExp(`^${id}`) });
const kSelect = () => within(detail()).queryByRole("combobox", { name: "hit @" });
const drawer = () => screen.queryByRole("complementary");

beforeEach(() => {
  vi.useFakeTimers();
  vi.setSystemTime(EVAL_T0);
  setVisibility("visible");
  routes = {
    [RECIPES]: recipes([wireRecipe()]),
    [RUNS_A]: runs([ITEM7, ITEM6]),
    "GET /eval/runs/7": run(wireRunDetail()),
    "GET /eval/runs/6": run(wireRunDetail({ id: 6 })),
    [Q7]: questions(ALL),
    "GET /eval/runs/6/questions": questions(UP_TO_5, { run_id: 6 }),
  };
  calls = fakeFetch((call) => {
    const reply = routes[`${call.method} ${call.url}`];
    if (!reply) {
      throw new Error(`unexpected ${call.method} ${call.url}`);
    }
    return reply();
  }).calls;
});
afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
  history.replaceState(null, "", "/");
});

describe("L Questions section", () => {
  test("L1 a COMPLETE current run fetches its questions once and lists them at k = 5", async () => {
    await setup();
    expect(count(Q7)).toBe(1);
    expect(within(detail()).getByRole("heading", { level: 3, name: "Questions (3)" })).toBeInTheDocument();
    expect(row("q-0003")).toHaveTextContent("rank 1");
    expect(row("q-0011")).toHaveTextContent("miss");
    expect(row("q-0019")).toHaveTextContent("excluded");
    expect(row("q-0011")).toHaveAccessibleName("q-0011, Which flag disables the borrow checker?, miss at k 5");
    const select = kSelect() as HTMLSelectElement;
    expect([...select.options].map((o) => o.value)).toEqual(["1", "3", "5", "10"]);
    expect(select.value).toBe("5");
    await tick(EVAL_RECIPES_POLL_MS);
    expect(count(Q7)).toBe(1);
  });

  test("L2 active and FAILED runs have no section and no request; a polled run turning COMPLETE fetches once", async () => {
    const PREPARING9 = wireRunListItem({ id: 9, status: "PREPARING", headline_metrics: null, finished_at: null });
    routes[RUNS_A] = runs([PREPARING9, ITEM7]);
    routes["GET /eval/runs/9"] = run(wireActiveDetail());
    routes["GET /eval/runs/9/questions"] = questions(ALL, { run_id: 9 });
    const { view } = await setup();
    expect(within(detail()).queryByRole("heading", { name: /^Questions/ })).toBeNull();
    expect(calls.some((c) => c.url.endsWith("/questions"))).toBe(false);

    routes["GET /eval/runs/9"] = run(wireRunDetail({ id: 9 }));
    await tick(EVAL_RUN_POLL_MS);
    expect(within(detail()).getByRole("heading", { level: 3, name: "Questions (3)" })).toBeInTheDocument();
    expect(count("GET /eval/runs/9/questions")).toBe(1);
    view.unmount();

    routes[RUNS_A] = runs([wireRunListItem({ id: 5, status: "FAILED", failure_reason: "recipe unreachable", headline_metrics: null })]);
    routes["GET /eval/runs/5"] = run(wireRunDetail({ id: 5, status: "FAILED", metrics: null, metrics_status: "none" }));
    await setup();
    expect(within(detail()).queryByRole("heading", { name: /^Questions/ })).toBeNull();
    expect(count("GET /eval/runs/5/questions")).toBe(0);
  });

  test("L3 stale scores: not scored, no k selector; INCOMPLETE: errored rows say error", async () => {
    routes["GET /eval/runs/7"] = run(wireRunDetail({ metrics_status: "stale" }));
    routes[Q7] = questions(
      ALL.map((q) => ({ ...q, scores: null, excluded: null })),
      { metrics_status: "stale" },
    );
    const { view } = await setup();
    expect(row("q-0003")).toHaveTextContent("not scored");
    expect(row("q-0019")).toHaveTextContent("not scored");
    expect(kSelect()).toBeNull();
    view.unmount();

    routes["GET /eval/runs/7"] = run(wireRunDetail({ status: "INCOMPLETE", failure_reason: "2 questions failed" }));
    routes[Q7] = questions([{ ...wireQuestion(), scores: null, excluded: null }, ERRORED], { metrics_status: "none" });
    await setup();
    expect(row("q-0020")).toHaveTextContent("error");
    expect(row("q-0003")).toHaveTextContent("not scored");
  });

  test("L4 golden set not on disk: a note with the short version, rows show a dash", async () => {
    routes["GET /eval/runs/7"] = run(wireRunDetail({ golden_version: "f".repeat(64) }));
    routes[Q7] = questions([{ ...wireQuestion(), question: null }], { golden_available: false });
    await setup();
    expect(within(detail()).getByText("Golden set ffffffff isn't on disk, so question text is hidden. Scores are still shown.")).toBeInTheDocument();
    expect(row("q-0003")).toHaveTextContent("—");
  });

  test("L5 changing k updates outcomes; a run without that k falls back and the fallback sticks", async () => {
    const { user } = await setup();
    await user.selectOptions(kSelect() as HTMLSelectElement, "10");
    expect(row("q-0011")).toHaveTextContent("rank 7");

    await user.click(within(detail()).getByRole("option", { name: /^Run 6/ }));
    await tick();
    expect((kSelect() as HTMLSelectElement).value).toBe("5");
    await user.click(within(detail()).getByRole("option", { name: /^Run 7/ }));
    await tick();
    expect((kSelect() as HTMLSelectElement).value).toBe("5");
    expect(row("q-0011")).toHaveTextContent("miss");
  });

  test("L6 loading skeleton; an error with Try again", async () => {
    routes[Q7] = pending;
    const { view } = await setup();
    expect(within(detail()).getByRole("heading", { level: 3, name: "Questions" })).toBeInTheDocument();
    expect(within(detail()).getByTestId("questions-loading").children).toHaveLength(3);
    view.unmount();

    routes[Q7] = () => json(500, { detail: "boom" });
    const { user } = await setup();
    expect(within(detail()).getByText("Couldn't load questions for run #7.")).toBeInTheDocument();
    routes[Q7] = questions(ALL);
    await user.click(within(detail()).getByRole("button", { name: "Try again" }));
    await tick();
    expect(within(detail()).getByRole("heading", { level: 3, name: "Questions (3)" })).toBeInTheDocument();
  });

  test("L7 a history click, a recipe switch and a newer run each remove q and close the drawer", async () => {
    const first = await setup("?tab=eval&recipe=recipe-a&q=q-0003");
    expect(drawer()).not.toBeNull();
    await first.user.click(within(detail()).getByRole("option", { name: /^Run 6/ }));
    await tick();
    expect(qParam()).toBeNull();
    expect(drawer()).toBeNull();
    first.view.unmount();

    const B = wireRecipe({ name: "recipe-b", latest_complete_run: null });
    routes[RECIPES] = recipes([wireRecipe(), B]);
    routes["GET /eval/runs?recipe=recipe-b"] = runs([]);
    const second = await setup("?tab=eval&recipe=recipe-a&q=q-0003");
    expect(drawer()).not.toBeNull();
    await second.user.click(screen.getByRole("option", { name: /^recipe-b/ }));
    await tick();
    expect(qParam()).toBeNull();
    expect(drawer()).toBeNull();
    second.view.unmount();

    routes[RECIPES] = recipes([wireRecipe()]);
    await setup("?tab=eval&recipe=recipe-a&q=q-0003");
    expect(drawer()).not.toBeNull();
    routes[RECIPES] = recipes([wireRecipe({ active_run: { id: 9, status: "PREPARING", queue_position: null } })]);
    routes[RUNS_A] = runs([wireRunListItem({ id: 9, status: "PREPARING", headline_metrics: null, finished_at: null }), ITEM7]);
    routes["GET /eval/runs/9"] = run(wireActiveDetail());
    await tick(EVAL_RECIPES_POLL_MS);
    expect(qParam()).toBeNull();
    expect(drawer()).toBeNull();
    expect(within(detail()).queryByRole("heading", { name: /^Questions/ })).toBeNull();
  });
});

describe("W drawer in S2", () => {
  test("W1 clicking a row opens the drawer, focuses its heading, marks the row and writes q by replace", async () => {
    const { user } = await setup();
    const push = vi.spyOn(history, "pushState");
    await user.click(row("q-0003"));
    expect(screen.getByRole("complementary", { name: "q-0003 · run #7" })).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "q-0003 · run #7" })).toHaveFocus();
    expect(row("q-0003")).toHaveAttribute("aria-selected", "true");
    expect(qParam()).toBe("q-0003");
    expect(push).not.toHaveBeenCalled();

    await user.click(screen.getByRole("button", { name: "Next question" }));
    expect(qParam()).toBe("q-0011");
    expect(row("q-0011")).toHaveAttribute("aria-selected", "true");
    expect(screen.getByRole("heading", { name: "q-0011 · run #7" })).toHaveFocus();
  });

  test("W4 Escape and Close remove q and return focus to the questions list on that row", async () => {
    const { user } = await setup();
    await user.click(row("q-0011"));
    await user.keyboard("{Escape}");
    expect(drawer()).toBeNull();
    expect(qParam()).toBeNull();
    expect(list()).toHaveFocus();
    expect(list()).toHaveAttribute("aria-activedescendant", row("q-0011").id);

    await user.keyboard("{ArrowDown}{Enter}");
    expect(qParam()).toBe("q-0019");
    await user.click(screen.getByRole("button", { name: "Close" }));
    expect(drawer()).toBeNull();
    expect(list()).toHaveFocus();
    expect(list()).toHaveAttribute("aria-activedescendant", row("q-0019").id);

    await user.keyboard("{Enter}");
    expect(drawer()).not.toBeNull();
    list().focus();
    await user.keyboard("{Escape}");
    expect(drawer()).toBeNull();
  });

  test("W4 after a close, another run's list does not take focus when it loads (review round 1)", async () => {
    const { user } = await setup();
    await user.click(row("q-0011"));
    await user.keyboard("{Escape}");
    expect(list()).toHaveFocus();
    const run6 = within(detail()).getByRole("option", { name: /^Run 6/ });
    await user.click(run6);
    await tick();
    expect(within(detail()).getByRole("heading", { level: 3, name: "Questions (1)" })).toBeInTheDocument();
    expect(list()).not.toHaveFocus();
    expect(within(detail()).getByRole("listbox", { name: "Runs" })).toHaveFocus();
  });

  test("W5 a deep link opens the drawer once questions load; an unknown q is removed", async () => {
    const slow = deferred();
    routes[Q7] = slow.reply;
    const { view } = await setup("?tab=eval&recipe=recipe-a&run=7&q=q-0011");
    expect(qParam()).toBe("q-0011");
    expect(drawer()).toBeNull();
    slow.resolve(json(200, questionsBody(ALL)));
    await tick();
    expect(screen.getByRole("complementary", { name: "q-0011 · run #7" })).toBeInTheDocument();
    expect(row("q-0011")).toHaveAttribute("aria-selected", "true");
    view.unmount();

    routes[Q7] = questions(ALL);
    await setup("?tab=eval&recipe=recipe-a&q=q-9999");
    expect(qParam()).toBeNull();
    expect(drawer()).toBeNull();
  });

  test("W7 changing k with the drawer open updates its outcome and the Within / Beyond split", async () => {
    const { user } = await setup("?tab=eval&q=q-0011");
    expect(screen.getByText("Miss at k = 5 (first hit at rank 7)")).toBeInTheDocument();
    expect(screen.getByRole("region", { name: "Beyond k = 5" })).toBeInTheDocument();
    await user.selectOptions(kSelect() as HTMLSelectElement, "10");
    expect(screen.getByText("Hit at rank 7")).toBeInTheDocument();
    expect(screen.queryByRole("region", { name: /^Beyond/ })).toBeNull();
  });

  test("W8 on the Ask tab nothing writes the URL and the drawer stays open for the return", async () => {
    const { view } = await setup("?tab=eval&q=q-0003");
    expect(drawer()).not.toBeNull();
    const replace = vi.spyOn(history, "replaceState");
    view.rerender(ui(false));
    await tick(EVAL_RECIPES_POLL_MS);
    expect(replace).not.toHaveBeenCalled();
    expect(drawer()).not.toBeNull();
    view.rerender(ui(true));
    await tick();
    expect(qParam()).toBe("q-0003");
    expect(screen.getByRole("complementary", { name: "q-0003 · run #7" })).toBeInTheDocument();
  });
});
