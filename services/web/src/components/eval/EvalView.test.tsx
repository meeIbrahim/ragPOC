import { act, cleanup as cleanupRender, render, screen, within } from "@testing-library/react";
import { StrictMode } from "react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, test, vi } from "vitest";
import type { WireRecipe } from "../../api/evalTypes";
import { EVAL_RECIPES_POLL_MS } from "../../limits";
import {
  EVAL_T0,
  questionsBody,
  recipesBody,
  runsBody,
  wireCompare,
  wireHistoryRecipe,
  wireLatest,
  wireQuestion,
  wireRecipe,
  wireRunDetail,
  wireRunListItem,
} from "../../test/evalFixtures";
import { fakeFetch, json, networkError, type FetchCall } from "../../test/fakeFetch";
import { setVisibility } from "../../test/fixtures";
import { LiveRegionProvider } from "../ui/LiveRegion";
import { ToastProvider } from "../ui/Toast";
import { EvalView } from "./EvalView";

type Reply = () => Response | Promise<Response>;

let reply: Reply;
let calls: FetchCall[];
/** S4 and S2-run routes by "METHOD url" (eval-ui-compare PD11); checked before the defaults. */
let routes: Record<string, Reply>;

const ok = (recipes: WireRecipe[]): Reply => () => json(200, recipesBody(recipes));
const status = (code: number, detail: string): Reply => () => json(code, { detail });
const pending: Reply = () => new Promise<Response>(() => {});

const A = wireRecipe();
const B = wireRecipe({ name: "recipe-b", fingerprint: "5e1d02aa99", latest_complete_run: null });
const OLD = wireHistoryRecipe();

async function tick(ms = 0) {
  await act(async () => {
    await vi.advanceTimersByTimeAsync(ms);
  });
}

function setup(active = true) {
  const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime });
  const view = render(<EvalView active={active} />);
  return { user, view };
}

const recipesPanel = () => screen.getByRole("region", { name: "Recipes" });
const detailPanel = () => screen.getByRole("region", { name: "Recipe details" });
const recipeCalls = () => calls.filter((c) => c.url === "/eval/recipes");
const param = () => new URLSearchParams(location.search).get("recipe");

beforeEach(() => {
  vi.useFakeTimers();
  vi.setSystemTime(EVAL_T0);
  setVisibility("visible");
  reply = ok([A, B]);
  routes = {};
  calls = fakeFetch((call) => {
    const route = routes[`${call.method} ${call.url}`];
    if (route) {
      return route();
    }
    // S2 asks for the selected recipe's history (eval-ui-run-control PD15); none here.
    if (call.method === "GET" && call.url.startsWith("/eval/runs?recipe=")) {
      return json(200, runsBody([]));
    }
    if (call.url !== "/eval/recipes") {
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

describe("S1 panel states (eval-ui-recipes A4)", () => {
  test("P1 first fetch pending: two skeleton rows, nothing selected", async () => {
    reply = pending;
    setup();
    await tick();
    expect(within(recipesPanel()).getByTestId("recipes-loading").children).toHaveLength(2);
    expect(within(detailPanel()).getByText("Select a recipe to see its runs.")).toBeInTheDocument();
  });

  test("P2 first fetch 503: unavailable card, nothing selected; the next poll recovers", async () => {
    reply = status(503, "evaluation service unavailable");
    setup();
    await tick();
    expect(within(recipesPanel()).getByText("Evaluation service unavailable")).toBeInTheDocument();
    expect(within(recipesPanel()).getByRole("button", { name: "Try again" })).toBeInTheDocument();
    expect(within(detailPanel()).getByText("Select a recipe to see its runs.")).toBeInTheDocument();

    reply = ok([A]);
    await tick(EVAL_RECIPES_POLL_MS);
    expect(within(recipesPanel()).queryByText("Evaluation service unavailable")).toBeNull();
    expect(screen.getByRole("listbox", { name: "Recipes" })).toBeInTheDocument();
  });

  test("P3 first fetch 500: Couldn't load recipes, Try again refetches", async () => {
    reply = status(500, "boom");
    const { user } = setup();
    await tick();
    expect(within(recipesPanel()).getByText("Couldn't load recipes.")).toBeInTheDocument();
    reply = ok([A]);
    await user.click(within(recipesPanel()).getByRole("button", { name: "Try again" }));
    await tick();
    expect(recipeCalls()).toHaveLength(2);
    expect(screen.getByRole("option", { name: /^recipe-a,/ })).toBeInTheDocument();
  });

  test("P4 empty list: the empty-state copy", async () => {
    reply = ok([]);
    setup();
    await tick();
    expect(within(recipesPanel()).getByText("No recipes configured.")).toBeInTheDocument();
    expect(within(recipesPanel()).getByText(/Add a recipe under/)).toHaveTextContent(
      "Add a recipe under [recipes] in the analytics config and restart analytics.",
    );
    expect(param()).toBeNull();
  });

  test("P5 a failed refresh keeps the rows and shows Can't refresh; the next success removes it", async () => {
    setup();
    await tick();
    reply = status(503, "evaluation service unavailable");
    await tick(EVAL_RECIPES_POLL_MS);
    expect(screen.getByRole("option", { name: /^recipe-a,/ })).toBeInTheDocument();
    expect(within(recipesPanel()).getByText("Can't refresh · evaluation service unavailable")).toBeInTheDocument();

    reply = networkError;
    await tick(EVAL_RECIPES_POLL_MS);
    expect(within(recipesPanel()).getByText("Can't refresh · retrying")).toBeInTheDocument();

    reply = ok([A, B]);
    await tick(EVAL_RECIPES_POLL_MS);
    expect(within(recipesPanel()).queryByText(/Can't refresh/)).toBeNull();
  });
});

describe("S1 selection and URL (eval-ui-recipes A5)", () => {
  test("P6 no param: the first configured recipe is selected by replaceState", async () => {
    const start = history.length;
    setup();
    await tick();
    expect(param()).toBe("recipe-a");
    expect(history.length, "replace, not push").toBe(start);
    expect(within(detailPanel()).getByRole("heading", { name: "recipe-a" })).toBeInTheDocument();
    expect(screen.getByRole("option", { name: /^recipe-a,/ })).toHaveAttribute("aria-selected", "true");
  });

  test("P6b under StrictMode the URL is written once", async () => {
    const replace = vi.spyOn(history, "replaceState");
    render(
      <StrictMode>
        <EvalView active />
      </StrictMode>,
    );
    await tick();
    const writes = replace.mock.calls.filter(([, , url]) => String(url).includes("recipe="));
    expect(writes).toHaveLength(1);
    expect(param()).toBe("recipe-a");
    replace.mockRestore();
  });

  test("P6c no URL write while the tab is inactive (review round 1 #2)", async () => {
    const { view } = setup();
    await tick();
    expect(param()).toBe("recipe-a");
    view.rerender(<EvalView active={false} />);
    act(() => {
      history.replaceState(null, "", "/");
      window.dispatchEvent(new PopStateEvent("popstate"));
    });
    await tick(EVAL_RECIPES_POLL_MS);
    expect(location.search, "Back to Ask leaves the Ask URL alone").toBe("");
    view.rerender(<EvalView active />);
    await tick();
    expect(param()).toBe("recipe-a");
  });

  test("P7 deep link kept; unknown name replaced; only history-only recipes select nothing", async () => {
    history.replaceState(null, "", "/?tab=eval&recipe=recipe-b");
    const first = setup();
    await tick();
    expect(within(detailPanel()).getByRole("heading", { name: "recipe-b" })).toBeInTheDocument();
    expect(param()).toBe("recipe-b");
    first.view.unmount();

    history.replaceState(null, "", "/?tab=eval&recipe=nope");
    const second = setup();
    await tick();
    expect(param()).toBe("recipe-a");
    expect(new URLSearchParams(location.search).get("tab"), "other params kept").toBe("eval");
    second.view.unmount();

    history.replaceState(null, "", "/?recipe=nope");
    reply = ok([OLD]);
    setup();
    await tick();
    expect(param()).toBeNull();
    expect(within(detailPanel()).getByText("Select a recipe to see its runs.")).toBeInTheDocument();
    expect(screen.getByRole("option", { name: /^recipe-old,/ })).toHaveAttribute("aria-selected", "false");
  });

  test("P7b a deep link survives a failed first load", async () => {
    history.replaceState(null, "", "/?recipe=recipe-b");
    reply = status(503, "evaluation service unavailable");
    setup();
    await tick();
    expect(param()).toBe("recipe-b");
    reply = ok([A, B]);
    await tick(EVAL_RECIPES_POLL_MS);
    expect(within(detailPanel()).getByRole("heading", { name: "recipe-b" })).toBeInTheDocument();
  });

  test("P8 selecting another row replaces the URL and the heading; a poll keeps it", async () => {
    reply = ok([A, B, OLD]);
    const { user } = setup();
    await tick();
    const start = history.length;
    await user.click(screen.getByRole("option", { name: /^recipe-b,/ }));
    expect(param()).toBe("recipe-b");
    expect(history.length).toBe(start);
    expect(within(detailPanel()).getByRole("heading", { name: "recipe-b" })).toBeInTheDocument();
    await tick(EVAL_RECIPES_POLL_MS);
    expect(screen.getByRole("option", { name: /^recipe-b,/ })).toHaveAttribute("aria-selected", "true");

    await user.click(screen.getByRole("option", { name: /^recipe-old,/ }));
    expect(param(), "history-only rows are selectable too").toBe("recipe-old");
  });

  test("P9 a selected recipe that disappears moves the selection to the first configured recipe", async () => {
    history.replaceState(null, "", "/?recipe=recipe-b");
    setup();
    await tick();
    expect(param()).toBe("recipe-b");
    reply = ok([A]);
    await tick(EVAL_RECIPES_POLL_MS);
    expect(param()).toBe("recipe-a");
    expect(within(detailPanel()).getByRole("heading", { name: "recipe-a" })).toBeInTheDocument();
  });

  test("P9b a recipe removed from config but with history stays selected under the divider", async () => {
    history.replaceState(null, "", "/?recipe=recipe-old");
    reply = ok([A, OLD]);
    setup();
    await tick();
    expect(param()).toBe("recipe-old");
    expect(screen.getByRole("option", { name: /^recipe-old,/ })).toHaveAttribute("aria-selected", "true");
  });
});

describe("S1 polling (eval-ui-recipes A1)", () => {
  test("P10 polls every EVAL_RECIPES_POLL_MS while active; none while inactive", async () => {
    const { view } = setup(false);
    await tick(EVAL_RECIPES_POLL_MS * 3);
    expect(recipeCalls()).toHaveLength(0);

    view.rerender(<EvalView active />);
    await tick();
    expect(recipeCalls()).toHaveLength(1);
    await tick(EVAL_RECIPES_POLL_MS);
    expect(recipeCalls()).toHaveLength(2);
    await tick(EVAL_RECIPES_POLL_MS);
    expect(recipeCalls()).toHaveLength(3);

    view.rerender(<EvalView active={false} />);
    await tick(EVAL_RECIPES_POLL_MS * 3);
    expect(recipeCalls()).toHaveLength(3);
  });
});

// ---- S4 Compare wiring (eval-ui-compare): spec V1, V2, V11–V14, W6, W7 ----

describe("S4 compare in the Evaluation tab (eval-ui-compare)", () => {
  const B8 = wireRecipe({ name: "recipe-b", fingerprint: "5e1d02aa99", latest_complete_run: wireLatest({ id: 8 }) });
  const ALL_RUNS = "GET /eval/runs";
  const C78 = "GET /eval/compare?a=7&b=8";
  const count = (key: string) => calls.filter((c) => `${c.method} ${c.url}` === key).length;
  const p = (name: string) => new URLSearchParams(location.search).get(name);
  const compareButton = () => within(recipesPanel()).getByRole("button", { name: "Compare runs" });
  const comparePanel = () => screen.queryByRole("region", { name: "Compare runs" });

  const wrapped = (active: boolean) => (
    <LiveRegionProvider>
      <ToastProvider>
        <EvalView active={active} />
      </ToastProvider>
    </LiveRegionProvider>
  );

  async function open(search: string, active = true) {
    history.replaceState(null, "", `/${search}`);
    const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime });
    const view = render(wrapped(active));
    await tick();
    return { user, view };
  }

  beforeEach(() => {
    reply = ok([A, B8]);
    routes = {
      [ALL_RUNS]: () => json(200, runsBody([wireRunListItem({ id: 8, recipe: "recipe-b" }), wireRunListItem({ id: 7 })])),
      [C78]: () => json(200, wireCompare()),
    };
  });

  test("V1 Compare runs is disabled with its helper while /recipes loads and when no recipe has a completed run", async () => {
    reply = pending;
    await open("?tab=eval");
    expect(compareButton()).toBeDisabled();
    expect(compareButton()).toHaveAccessibleDescription("No completed runs yet");
    cleanupRender();

    reply = ok([B, wireRecipe({ name: "recipe-c", latest_complete_run: null })]);
    await open("?tab=eval");
    expect(compareButton()).toBeDisabled();
    expect(screen.getByText("No completed runs yet")).toBeInTheDocument();
    cleanupRender();

    reply = ok([A, B]);
    await open("?tab=eval");
    expect(compareButton()).toBeEnabled();
    expect(screen.queryByText("No completed runs yet")).toBeNull();
  });

  test("V2 a click pushes compare and removes q; S4 resolves the pair by replace; S1 has no selection", async () => {
    const { user } = await open("?tab=eval&recipe=recipe-a&q=q-0003");
    const len = history.length;
    await user.click(compareButton());
    await tick();
    expect(history.length).toBe(len + 1);
    expect(p("compare")).toBe("7,8");
    expect(p("q")).toBeNull();
    expect(comparePanel()).not.toBeNull();
    expect(screen.queryByRole("region", { name: "Recipe details" })).toBeNull();
    expect(within(recipesPanel()).getAllByRole("option").every((o) => o.getAttribute("aria-selected") === "false")).toBe(true);
    expect(count(C78)).toBe(1);
  });

  test("V11 Close and Back both leave S4 for the recipe still in the URL", async () => {
    const { user } = await open("?tab=eval&recipe=recipe-a");
    await user.click(compareButton());
    await tick();
    await user.click(screen.getByRole("button", { name: "Close compare" }));
    await tick();
    expect(p("compare")).toBeNull();
    expect(within(detailPanel()).getByRole("heading", { name: "recipe-a" })).toBeInTheDocument();

    await user.click(compareButton());
    await tick();
    expect(comparePanel()).not.toBeNull();
    // jsdom's history.back() fires no popstate here; restore the entry before S4 opened by hand.
    act(() => {
      history.replaceState(null, "", "/?tab=eval&recipe=recipe-a");
      window.dispatchEvent(new PopStateEvent("popstate"));
    });
    await tick();
    expect(comparePanel()).toBeNull();
    expect(within(detailPanel()).getByRole("heading", { name: "recipe-a" })).toBeInTheDocument();
  });

  test("V12 clicking a recipe in S1 while S4 is open leaves S4 and shows that recipe (D2)", async () => {
    const { user } = await open("?tab=eval&recipe=recipe-a&compare=7,8&q=q-0004");
    expect(comparePanel()).not.toBeNull();
    const len = history.length;
    await user.click(screen.getByRole("option", { name: /^recipe-b,/ }));
    await tick();
    expect(p("compare")).toBeNull();
    expect(p("q")).toBeNull();
    expect(p("recipe")).toBe("recipe-b");
    expect(history.length).toBe(len);
    expect(within(detailPanel()).getByRole("heading", { name: "recipe-b" })).toBeInTheDocument();
  });

  test("V13 a new latestCompleteRun id in polled /recipes refetches the runs once; pair and result stay", async () => {
    await open("?tab=eval&compare=7,8");
    expect(count(ALL_RUNS)).toBe(1);
    await tick(EVAL_RECIPES_POLL_MS);
    expect(count(ALL_RUNS)).toBe(1);
    reply = ok([A, wireRecipe({ ...B8, latest_complete_run: wireLatest({ id: 9 }) })]);
    await tick(EVAL_RECIPES_POLL_MS);
    expect(count(ALL_RUNS)).toBe(2);
    expect(p("compare")).toBe("7,8");
    expect(count(C78)).toBe(1);
    expect(screen.getByRole("table", { name: "Metrics" })).toBeInTheDocument();
  });

  test("V14 no requests and no URL writes on the Ask tab; S4 is still shown on return", async () => {
    const { view } = await open("?tab=ask&compare=", false);
    await tick(EVAL_RECIPES_POLL_MS * 2);
    expect(calls).toHaveLength(0);
    expect(p("compare")).toBe("");
    view.rerender(wrapped(true));
    await tick();
    expect(p("compare")).toBe("7,8");
    view.rerender(wrapped(false));
    const before = calls.length;
    await tick(EVAL_RECIPES_POLL_MS * 2);
    expect(calls).toHaveLength(before);
    expect(comparePanel()).not.toBeNull();
  });

  test("W6 and W7: flip k 10 chosen in S4 shows in S2 after Close; S2's cached questions make no second request", async () => {
    routes["GET /eval/runs?recipe=recipe-a"] = () => json(200, runsBody([wireRunListItem({ id: 7 })]));
    routes["GET /eval/runs/7"] = () => json(200, wireRunDetail());
    routes["GET /eval/runs/7/questions"] = () =>
      json(200, questionsBody([wireQuestion(), wireQuestion({ id: "q-0004", question: "How do I drain a node?" })]));
    const { user } = await open("?tab=eval&recipe=recipe-a");
    expect(count("GET /eval/runs/7/questions")).toBe(1);
    expect(within(detailPanel()).getByRole("combobox", { name: "hit @" })).toHaveValue("5");

    await user.click(compareButton());
    await tick();
    await user.click(within(screen.getByRole("listbox", { name: "A only" })).getByRole("option", { name: /^q-0004/ }));
    await tick();
    expect(screen.getByRole("complementary", { name: "q-0004 · run #7" })).toBeInTheDocument();
    expect(count("GET /eval/runs/7/questions")).toBe(1);

    await user.selectOptions(screen.getByRole("combobox", { name: "Flips at k" }), "10");
    await user.click(screen.getByRole("button", { name: "Close compare" }));
    await tick();
    expect(within(detailPanel()).getByRole("combobox", { name: "hit @" })).toHaveValue("10");
  });
});
