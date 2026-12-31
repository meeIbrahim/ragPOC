import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, test, vi } from "vitest";
import type { WireQuestion, WireQuestions } from "../../api/evalTypes";
import { QuestionsCacheProvider } from "../../hooks/useRunQuestions";
import { questionsBody, wireContext, wireMissQuestion, wireQuestion } from "../../test/evalFixtures";
import { fakeFetch, json } from "../../test/fakeFetch";
import { QuestionDrawer } from "./QuestionDrawer";

// Spec W2, W3, W6 (eval-ui-questions A6, A7, D1, PD8). The drawer is rendered alone, as S4 will.

let body: () => Response | Promise<Response>;

const ERRORED = wireQuestion({ id: "q-0020", error: "deadline exceeded", contexts: null, scores: null });
const EXCLUDED = wireQuestion({ id: "q-0019", question: "What is the boiling point of mercury on Mars?", excluded: true, scores: null, contexts: [wireContext({ matched_spans: null })] });
const UNSCORED = wireQuestion({ id: "q-0021", excluded: null, scores: null });
const ALL = [wireQuestion(), wireMissQuestion(), EXCLUDED, ERRORED, UNSCORED];

function serve(questions: WireQuestion[], over: Partial<WireQuestions> = {}) {
  body = () => json(200, questionsBody(questions, over));
}

function setup(questionId: string, opts: { runId?: number; k?: number | null; questionIds?: string[]; provider?: boolean } = {}) {
  const onNavigate = vi.fn();
  const onClose = vi.fn();
  const user = userEvent.setup();
  const drawer = (
    <QuestionDrawer
      runId={opts.runId ?? 7}
      questionId={questionId}
      questionIds={opts.questionIds}
      k={opts.k === undefined ? 5 : opts.k}
      goldenVersion="v1"
      active
      onNavigate={onNavigate}
      onClose={onClose}
    />
  );
  const view = render(opts.provider ? <QuestionsCacheProvider>{drawer}</QuestionsCacheProvider> : drawer);
  return { onNavigate, onClose, user, view };
}

const aside = () => screen.getByRole("complementary");

beforeEach(() => {
  serve(ALL);
  fakeFetch(() => body());
});
afterEach(() => {
  vi.unstubAllGlobals();
});

describe("QuestionDrawer states (W2)", () => {
  test("hit: header, question, meta, coverage, Within group with a matched span; heading focused", async () => {
    setup("q-0003");
    await screen.findByText("Hit at rank 1");
    expect(screen.getByRole("complementary", { name: "q-0003 · run #7" })).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "q-0003 · run #7" })).toHaveFocus();
    expect(screen.getByText("What is the default termination grace period for a pod?")).toHaveAttribute("dir", "auto");
    expect(screen.getByText("single_fact · 182 ms")).toBeInTheDocument();
    expect(screen.getByText("Evidence coverage")).toBeInTheDocument();
    expect(screen.getByText("@5")).toBeInTheDocument();
    expect(screen.getAllByText("1.00")).toHaveLength(2);
    const within5 = screen.getByRole("region", { name: "Within k = 5" });
    expect(within5.querySelectorAll("mark")).toHaveLength(1);
    expect(screen.queryByRole("region", { name: "Beyond k = 5" })).toBeNull();
  });

  test("miss beyond k: the matched chunk sits in the Beyond group", async () => {
    setup("q-0011");
    await screen.findByText("Miss at k = 5 (first hit at rank 7)");
    const beyond = screen.getByRole("region", { name: "Beyond k = 5" });
    expect(within(beyond).getByText("rust-reference-unsafe.md")).toBeInTheDocument();
    expect(beyond.querySelectorAll("mark")).toHaveLength(1);
    expect(within(screen.getByRole("region", { name: "Within k = 5" })).getByText("rust-book-ch04.md")).toBeInTheDocument();
  });

  test("error, excluded and not scored", async () => {
    const { view } = setup("q-0020");
    await screen.findByText("Query failed");
    expect(screen.getByText("deadline exceeded")).toBeInTheDocument();
    expect(screen.getByText("This query failed, so nothing was retrieved.")).toBeInTheDocument();
    expect(screen.queryByText("Evidence coverage")).toBeNull();
    expect(aside().querySelector("article")).toBeNull();
    view.unmount();

    const ex = setup("q-0019");
    await screen.findByText("Excluded");
    expect(screen.getByText(/^Unanswerable question: excluded from Recall, MRR and coverage/)).toBeInTheDocument();
    expect(aside().querySelectorAll("article")).toHaveLength(1);
    expect(aside().querySelector("mark")).toBeNull();
    ex.view.unmount();

    setup("q-0021");
    await screen.findByText("Not scored");
    expect(screen.queryByText("Evidence coverage")).toBeNull();
    expect(aside().querySelectorAll("article")).toHaveLength(1);
  });

  test("golden set not on disk: no question text, a note, spans still shown", async () => {
    serve([wireQuestion({ question: null })], { golden_available: false });
    setup("q-0003");
    await screen.findByText("Question text unavailable (golden set v1 not on disk).");
    expect(screen.queryByText("What is the default termination grace period for a pod?")).toBeNull();
    expect(aside().querySelectorAll("mark")).toHaveLength(1);
  });

  test("no chunks returned; k = 10 moves the rank-7 chunk into Within", async () => {
    serve([wireQuestion({ contexts: [] }), wireMissQuestion()]);
    const { view } = setup("q-0003");
    await screen.findByText("No chunks were returned.");
    view.unmount();
    setup("q-0011", { k: 10 });
    await screen.findByText("Hit at rank 7");
    expect(screen.queryByRole("region", { name: "Beyond k = 10" })).toBeNull();
  });
});

describe("QuestionDrawer navigation (W3)", () => {
  test("Previous and Next walk the source list, disabled at the ends; Close and Escape call onClose", async () => {
    const ids = ["q-0003", "q-0011", "q-0019"];
    const first = setup("q-0003", { questionIds: ids });
    await screen.findByText("Hit at rank 1");
    expect(screen.getByRole("button", { name: "Previous question" })).toBeDisabled();
    await first.user.click(screen.getByRole("button", { name: "Next question" }));
    expect(first.onNavigate).toHaveBeenLastCalledWith("q-0011");

    first.view.rerender(
      <QuestionDrawer runId={7} questionId="q-0019" questionIds={ids} k={5} goldenVersion="v1" active onNavigate={first.onNavigate} onClose={first.onClose} />,
    );
    await screen.findByText("Excluded");
    expect(screen.getByRole("heading", { name: "q-0019 · run #7" })).toHaveFocus();
    expect(screen.getByRole("button", { name: "Next question" })).toBeDisabled();
    await first.user.click(screen.getByRole("button", { name: "Previous question" }));
    expect(first.onNavigate).toHaveBeenLastCalledWith("q-0011");

    await first.user.click(screen.getByRole("button", { name: "Close" }));
    expect(first.onClose).toHaveBeenLastCalledWith("q-0019");
    screen.getByRole("heading", { name: "q-0019 · run #7" }).focus();
    await first.user.keyboard("{Escape}");
    expect(first.onClose).toHaveBeenCalledTimes(2);
  });

  test("without questionIds the payload order is the source list", async () => {
    const { user, onNavigate } = setup("q-0011");
    await screen.findByText(/^Miss at k = 5/);
    await user.click(screen.getByRole("button", { name: "Next question" }));
    expect(onNavigate).toHaveBeenLastCalledWith("q-0019");
    await user.click(screen.getByRole("button", { name: "Previous question" }));
    expect(onNavigate).toHaveBeenLastCalledWith("q-0003");
  });

  test("an id the payload lacks renders nothing", async () => {
    const { view } = setup("q-9999");
    await waitFor(() => expect(view.container).toBeEmptyDOMElement());
  });
});

describe("QuestionDrawer fetch on demand (W6)", () => {
  test("uncached run: skeleton, then content; works with and without a provider", async () => {
    let release: (r: Response) => void = () => {};
    body = () => new Promise<Response>((r) => (release = r));
    const { view } = setup("q-0003", { runId: 8 });
    expect(screen.getByRole("heading", { name: "q-0003 · run #8" })).toBeInTheDocument();
    expect(screen.getByTestId("drawer-loading")).toBeInTheDocument();
    release(json(200, questionsBody(ALL, { run_id: 8 })));
    await screen.findByText("Hit at rank 1");
    expect(screen.queryByTestId("drawer-loading")).toBeNull();
    view.unmount();

    serve(ALL, { run_id: 8 });
    setup("q-0011", { runId: 8, provider: true });
    await screen.findByText(/^Miss at k = 5/);
  });

  test("a 500 shows the error and Try again recovers", async () => {
    body = () => json(500, { detail: "boom" });
    const { user } = setup("q-0003", { runId: 8 });
    await screen.findByText("Couldn't load questions for run #8.");
    serve(ALL, { run_id: 8 });
    await user.click(screen.getByRole("button", { name: "Try again" }));
    await screen.findByText("Hit at rank 1");
  });
});
