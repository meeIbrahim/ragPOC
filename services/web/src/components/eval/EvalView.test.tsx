import { act, render, screen, within } from "@testing-library/react";
import { StrictMode } from "react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, test, vi } from "vitest";
import type { WireRecipe } from "../../api/evalTypes";
import { EVAL_RECIPES_POLL_MS } from "../../limits";
import { EVAL_T0, recipesBody, runsBody, wireHistoryRecipe, wireRecipe } from "../../test/evalFixtures";
import { fakeFetch, json, networkError, type FetchCall } from "../../test/fakeFetch";
import { setVisibility } from "../../test/fixtures";
import { EvalView } from "./EvalView";

type Reply = () => Response | Promise<Response>;

let reply: Reply;
let calls: FetchCall[];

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
  calls = fakeFetch((call) => {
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
