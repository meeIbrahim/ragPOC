import { act, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useState } from "react";
import { afterEach, beforeEach, describe, expect, test, vi } from "vitest";
import { fromRecipes, type WireCompare, type WireRunListItem } from "../../api/evalTypes";
import { QuestionsCacheProvider } from "../../hooks/useRunQuestions";
import {
  EVAL_T0,
  questionsBody,
  recipesBody,
  runsBody,
  wireCompare,
  wireFlips,
  wireLatest,
  wireQuestion,
  wireRecipe,
  wireRunListItem,
} from "../../test/evalFixtures";
import { fakeFetch, json, type FetchCall } from "../../test/fakeFetch";
import { setVisibility } from "../../test/fixtures";
import { ComparePanel } from "./ComparePanel";

// S4 panel over fake /eval/* (eval-ui-compare): spec V3–V10, W1–W5.

type Reply = (call: FetchCall) => Response | Promise<Response>;

let routes: Record<string, Reply>;
let calls: FetchCall[];
let compareReply: Reply;

const RUNS = "GET /eval/runs";
const C78 = "GET /eval/compare?a=7&b=8";

const RECIPES = fromRecipes(
  recipesBody([wireRecipe(), wireRecipe({ name: "recipe-b", latest_complete_run: wireLatest({ id: 8 }) })]),
);
const item = (id: number, recipe: string, over: Partial<WireRunListItem> = {}) =>
  wireRunListItem({ id, recipe, finished_at: new Date(EVAL_T0 - id * 60_000).toISOString(), ...over });
const RUN_LIST = [item(8, "recipe-b"), item(7, "recipe-a"), item(6, "recipe-a")];

/** A compare body for any pair: the fixture with the request's ids. */
function compareFor(call: FetchCall, over: Partial<WireCompare> = {}): Response {
  const q = new URL(call.url, "http://x").searchParams;
  const base = wireCompare();
  return json(200, wireCompare({ a: { ...base.a, id: Number(q.get("a")) }, b: { ...base.b, id: Number(q.get("b")) }, ...over }));
}

async function tick(ms = 0) {
  await act(async () => {
    await vi.advanceTimersByTimeAsync(ms);
  });
}

function Harness({ active }: { active: boolean }) {
  const [k, setK] = useState<number | null>(null);
  return (
    <QuestionsCacheProvider>
      <section aria-label="Compare runs">
        <ComparePanel active={active} recipes={RECIPES} preferredK={k} onK={setK} />
      </section>
    </QuestionsCacheProvider>
  );
}

async function setup(search = "?tab=eval&compare=") {
  history.replaceState(null, "", `/${search}`);
  const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime });
  const view = render(<Harness active />);
  await tick();
  return { user, view };
}

const count = (key: string) => calls.filter((c) => `${c.method} ${c.url}` === key).length;
const compares = () => calls.filter((c) => c.url.startsWith("/eval/compare"));
const param = (name: string) => new URLSearchParams(location.search).get(name);
const picker = (side: "A" | "B") => screen.queryByRole("combobox", { name: side });
const flipList = (label: "A only" | "B only") => screen.getByRole("listbox", { name: label });
const flipRow = (label: "A only" | "B only", id: string) => within(flipList(label)).getByRole("option", { name: new RegExp(`^${id}`) });
const kSelect = () => screen.getByRole("combobox", { name: "Flips at k" });
const drawer = () => screen.queryByRole("complementary");

beforeEach(() => {
  vi.useFakeTimers();
  vi.setSystemTime(EVAL_T0);
  setVisibility("visible");
  compareReply = (call) => compareFor(call);
  routes = {
    [RUNS]: () => json(200, runsBody(RUN_LIST)),
    "GET /eval/runs/7/questions": () =>
      json(200, questionsBody([wireQuestion({ id: "q-0004", question: "How do I drain a node?" }), wireQuestion({ id: "q-0015", question: "Where is the TLS config?" })])),
    "GET /eval/runs/8/questions": () => json(200, questionsBody([wireQuestion({ id: "q-0007", question: "How do I pin a crate version?" })], { run_id: 8 })),
  };
  calls = fakeFetch((call) => {
    if (call.url.startsWith("/eval/compare")) {
      return compareReply(call);
    }
    const reply = routes[`${call.method} ${call.url}`];
    if (!reply) {
      throw new Error(`unexpected ${call.method} ${call.url}`);
    }
    return reply(call);
  }).calls;
});
afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
  history.replaceState(null, "", "/");
});

describe("V S4 panel", () => {
  test("V3 defaults resolve and are written by replace; identity, deltas, McNemar and flips at k 5", async () => {
    const len = history.length;
    await setup();
    expect(param("compare")).toBe("7,8");
    expect(history.length).toBe(len);
    expect(picker("A")).toHaveValue("7");
    expect(picker("B")).toHaveValue("8");
    expect(screen.getByText("Golden 3f9a01c2 · corpus 77aa88bb · k 10 · 21 scored questions")).toBeInTheDocument();
    expect(screen.getByRole("table", { name: "Metrics" })).toBeInTheDocument();
    expect(screen.getByText("p = 1.000   n = 21   discordant 2 (A only 1, B only 1)", { normalizer: (t) => t })).toBeInTheDocument();
    expect(kSelect()).toHaveValue("5");
    expect(screen.getByRole("heading", { name: "A only (1)" })).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "B only (1)" })).toBeInTheDocument();
    expect(flipRow("A only", "q-0004")).toHaveAccessibleName("q-0004, How do I drain a node?, hit by A at rank 4");
    expect(count(RUNS)).toBe(1);
    expect(compares().map((c) => c.url)).toEqual(["/eval/compare?a=7&b=8"]);
    expect(screen.queryByText(/same index fingerprint/)).toBeNull();
  });

  test("V3 the table skeleton shows while the compare loads", async () => {
    compareReply = () => new Promise<Response>(() => {});
    await setup();
    expect(screen.getByTestId("deltas-loading")).toBeInTheDocument();
    expect(picker("A")).toBeEnabled();
  });

  test("V4 a picker change replaces compare, removes q and sends one request for the new pair", async () => {
    const { user } = await setup("?tab=eval&compare=7,8&q=q-0004");
    const len = history.length;
    await user.selectOptions(picker("B") as HTMLElement, "6");
    await tick();
    expect(param("compare")).toBe("7,6");
    expect(param("q")).toBeNull();
    expect(history.length).toBe(len);
    expect(compares().map((c) => c.url)).toEqual(["/eval/compare?a=7&b=8", "/eval/compare?a=7&b=6"]);
  });

  test("V5 an unknown side falls back to its default and the URL is rewritten; a bad param uses both defaults", async () => {
    await setup("?tab=eval&compare=6,99");
    expect(param("compare")).toBe("6,8");
    expect(compares().map((c) => c.url)).toEqual(["/eval/compare?a=6&b=8"]);
    await setup("?tab=eval&compare=abc");
    expect(param("compare")).toBe("7,8");
  });

  test("V6 a 409 shows the refusal card with the detail verbatim and no identity or table", async () => {
    const detail = "runs are not comparable: golden_version differs (v1 vs v2); k differs (10 vs 5)";
    compareReply = () => json(409, { detail });
    await setup();
    expect(screen.getByText("These runs can't be compared")).toBeInTheDocument();
    expect(screen.getByText(detail)).toBeInTheDocument();
    expect(screen.getByText("Pick two completed runs scored on the same golden set, corpus and k.")).toBeInTheDocument();
    expect(screen.queryByRole("table")).toBeNull();
    expect(screen.queryByText(/^Golden /)).toBeNull();
    await tick(60_000);
    expect(compares()).toHaveLength(1);
  });

  test("V7 a 404 on b: note, b resets to its default without that run, runs refetched", async () => {
    compareReply = (call) => (call.url === "/eval/compare?a=7&b=8" ? json(404, { detail: "run 8 not found" }) : compareFor(call));
    let listed = RUN_LIST;
    routes[RUNS] = () => {
      const body = json(200, runsBody(listed));
      listed = RUN_LIST.filter((r) => r.id !== 8);
      return body;
    };
    const { user } = await setup();
    await tick();
    expect(screen.getByText("Run #8 no longer exists.")).toBeInTheDocument();
    expect(param("compare")).toBe("7,6");
    expect(picker("B")).toHaveValue("6");
    expect(count(RUNS)).toBe(2);
    expect(compares().map((c) => c.url)).toEqual(["/eval/compare?a=7&b=8", "/eval/compare?a=7&b=6"]);
    // The note stays until the next picker change.
    await user.selectOptions(picker("A") as HTMLElement, "6");
    await tick();
    expect(screen.queryByText("Run #8 no longer exists.")).toBeNull();
  });

  test("V7 the note also clears on a pair change from the URL (Back / Forward)", async () => {
    compareReply = (call) => (call.url === "/eval/compare?a=7&b=8" ? json(404, { detail: "run 8 not found" }) : compareFor(call));
    await setup();
    await tick();
    expect(screen.getByText("Run #8 no longer exists.")).toBeInTheDocument();
    act(() => {
      history.replaceState(null, "", "/?tab=eval&compare=6,7");
      window.dispatchEvent(new PopStateEvent("popstate"));
    });
    await tick();
    expect(screen.queryByText("Run #8 no longer exists.")).toBeNull();
  });

  test("V7 a 404 whose detail names neither run resets both sides", async () => {
    let first = true;
    compareReply = (call) => {
      if (first) {
        first = false;
        return json(404, { detail: "not found" });
      }
      return compareFor(call);
    };
    routes[RUNS] = () => json(200, runsBody([...RUN_LIST, item(5, "recipe-b")]));
    await setup("?tab=eval&compare=7,8");
    await tick();
    expect(screen.getByText("Runs #7 and #8 no longer exist.")).toBeInTheDocument();
    expect(param("compare")).toBe("6,5");
  });

  test("V8 a 500 offers Try again, which resends; a 503 shows the unavailable card", async () => {
    compareReply = () => json(500, { detail: "boom" });
    const { user } = await setup();
    expect(screen.getByText("Couldn't compare runs #7 and #8.")).toBeInTheDocument();
    compareReply = (call) => compareFor(call);
    await user.click(screen.getByRole("button", { name: "Try again" }));
    await tick();
    expect(count(C78)).toBe(2);
    expect(screen.getByRole("table", { name: "Metrics" })).toBeInTheDocument();

    compareReply = () => json(503, { detail: "evaluation service unavailable" });
    await setup("?tab=eval&compare=7,6");
    expect(screen.getByText("Evaluation service unavailable")).toBeInTheDocument();
  });

  test("V8 a runs-list error offers Try again; a 503 shows the unavailable card", async () => {
    routes[RUNS] = () => json(500, { detail: "boom" });
    await setup();
    expect(screen.getByText("Couldn't load runs.")).toBeInTheDocument();
    expect(compares()).toHaveLength(0);
    routes[RUNS] = () => json(503, { detail: "down" });
    await setup();
    expect(screen.getByText("Evaluation service unavailable")).toBeInTheDocument();
  });

  test("V9 fewer than two COMPLETE runs: message, no pickers, no compare request", async () => {
    routes[RUNS] = () => json(200, runsBody([item(7, "recipe-a"), item(9, "recipe-b", { status: "RUNNING" })]));
    await setup();
    expect(screen.getByText("Comparing needs two completed runs. Run an evaluation on each recipe first.")).toBeInTheDocument();
    expect(picker("A")).toBeNull();
    expect(compares()).toHaveLength(0);
  });

  test("V10 the same-fingerprint note; the same run twice shows zero deltas and no flips", async () => {
    const zero = { a: 0.5, b: 0.5, delta: 0 };
    compareReply = (call) =>
      compareFor(call, {
        same_fingerprint: true,
        metrics: { ...wireCompare().metrics, recall_at: { "5": zero }, mrr: zero },
        flips: { "5": wireFlips({ a_only_count: 0, b_only_count: 0, a_only: [], b_only: [] }) },
      });
    await setup("?tab=eval&compare=7,7");
    expect(param("compare")).toBe("7,7");
    expect(screen.getByText("Both runs used the same index fingerprint, so differences come from run-to-run variation.")).toBeInTheDocument();
    expect(screen.getByRole("rowheader", { name: "Recall@5" }).closest("tr")).toHaveTextContent("0.5000.5000.000");
    expect(screen.getByText("No flips at k = 5: both runs hit the same questions.")).toBeInTheDocument();
    expect(screen.queryByRole("listbox")).toBeNull();
  });

  test("Close removes compare and q", async () => {
    const { user } = await setup("?tab=eval&recipe=recipe-a&compare=7,8&q=q-0004");
    await user.click(screen.getByRole("button", { name: "Close compare" }));
    expect(param("compare")).toBeNull();
    expect(param("q")).toBeNull();
    expect(param("recipe")).toBe("recipe-a");
  });
});

describe("W drawer from flips", () => {
  test("W1 an A-only row opens the drawer on run a with q written; a B-only row on run b", async () => {
    const { user } = await setup("?tab=eval&compare=7,8");
    const len = history.length;
    await user.click(flipRow("A only", "q-0004"));
    await tick();
    expect(param("q")).toBe("q-0004");
    expect(history.length).toBe(len);
    expect(screen.getByRole("complementary", { name: "q-0004 · run #7" })).toBeInTheDocument();
    expect(flipRow("A only", "q-0004")).toHaveAttribute("aria-selected", "true");
    await user.click(flipRow("B only", "q-0007"));
    await tick();
    expect(screen.getByRole("complementary", { name: "q-0007 · run #8" })).toBeInTheDocument();
    expect(flipRow("A only", "q-0004")).toHaveAttribute("aria-selected", "false");
  });

  test("W2 Previous / Next walk the column; disabled at the ends", async () => {
    compareReply = (call) =>
      compareFor(call, {
        flips: {
          "5": wireFlips({
            a_only_count: 2,
            a_only: [
              { id: "q-0004", question: "How do I drain a node?", a_first_hit_rank: 4, b_first_hit_rank: null },
              { id: "q-0015", question: "Where is the TLS config?", a_first_hit_rank: 5, b_first_hit_rank: null },
            ],
          }),
        },
      });
    const { user } = await setup("?tab=eval&compare=7,8&q=q-0004");
    expect(screen.getByRole("button", { name: "Previous question" })).toBeDisabled();
    await user.click(screen.getByRole("button", { name: "Next question" }));
    await tick();
    expect(param("q")).toBe("q-0015");
    expect(screen.getByRole("complementary", { name: "q-0015 · run #7" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Next question" })).toBeDisabled();
  });

  test("W3 Esc and Close remove q and return focus to the column at the row", async () => {
    const { user } = await setup("?tab=eval&compare=7,8&q=q-0007");
    expect(drawer()).not.toBeNull();
    await user.keyboard("{Escape}");
    await tick();
    expect(param("q")).toBeNull();
    expect(drawer()).toBeNull();
    expect(flipList("B only")).toHaveFocus();
    expect(flipList("B only")).toHaveAttribute("aria-activedescendant", "flip-b-0");

    await user.click(flipRow("A only", "q-0004"));
    await tick();
    await user.click(screen.getByRole("button", { name: "Close" }));
    await tick();
    expect(param("q")).toBeNull();
    expect(flipList("A only")).toHaveFocus();
  });

  test("W4 a k change keeps the drawer while q is still a flip, else closes it and removes q", async () => {
    const { user } = await setup("?tab=eval&compare=7,8&q=q-0004");
    await user.selectOptions(kSelect(), "10");
    await tick();
    expect(param("q")).toBe("q-0004");
    expect(screen.getByRole("complementary", { name: "q-0004 · run #7" })).toBeInTheDocument();
    await user.selectOptions(kSelect(), "5");
    await user.click(flipRow("B only", "q-0007"));
    await tick();
    await user.selectOptions(kSelect(), "10");
    await tick();
    expect(param("q")).toBeNull();
    expect(drawer()).toBeNull();
    expect(screen.getByText("None at k = 10.")).toBeInTheDocument();
  });

  test("W5 a deep-linked q opens once compare and questions load; an unknown q is removed with no drawer", async () => {
    await setup("?tab=eval&compare=7,8&q=q-0004");
    expect(screen.getByRole("complementary", { name: "q-0004 · run #7" })).toBeInTheDocument();
    expect(count("GET /eval/runs/7/questions")).toBe(1);
    await setup("?tab=eval&compare=7,8&q=q-0099");
    expect(param("q")).toBeNull();
    expect(drawer()).toBeNull();
  });
});
