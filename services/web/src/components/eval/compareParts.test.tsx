import { act, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, test, vi } from "vitest";
import { fromCompare } from "../../api/evalTypes";
import { wireCompare } from "../../test/evalFixtures";
import { deltaRows, type FlipRow, type PickerGroup } from "./compareModel";
import { DeltaTable } from "./DeltaTable";
import { FlipList } from "./FlipList";
import { McNemarCard } from "./McNemarCard";
import { RunPicker } from "./RunPicker";

// Spec U1–U4 (eval-ui-compare A4, A7, A8, A9, PD6).

const GROUPS: PickerGroup[] = [
  {
    recipe: "recipe-a",
    options: [
      { id: 7, label: "recipe-a · run #7 · 2 h ago", current: true },
      { id: 4, label: "recipe-a · run #4 · 1 d ago (golden 1a2b3c4d, old)", current: false },
    ],
  },
  { recipe: "recipe-b", options: [{ id: 8, label: "recipe-b · run #8 · 1 h ago · scores stale", current: true }] },
];

describe("U1 RunPicker", () => {
  test("labelled select, one optgroup per recipe, option text with suffixes, onChange with the id", async () => {
    const onChange = vi.fn();
    render(<RunPicker label="A" id="pick-a" groups={GROUPS} value={7} onChange={onChange} />);
    const select = screen.getByRole("combobox", { name: "A" });
    expect(select).toHaveValue("7");
    expect(screen.getAllByRole("group").map((g) => g.getAttribute("label"))).toEqual(["recipe-a", "recipe-b"]);
    expect(within(screen.getAllByRole("group")[0] as HTMLElement).getAllByRole("option").map((o) => o.textContent)).toEqual([
      "recipe-a · run #7 · 2 h ago",
      "recipe-a · run #4 · 1 d ago (golden 1a2b3c4d, old)",
    ]);
    expect(screen.getByRole("option", { name: /scores stale/ })).toBeInTheDocument();
    await userEvent.setup().selectOptions(select, "8");
    expect(onChange).toHaveBeenCalledWith(8);
  });

  test("disabled with no value while runs load", () => {
    render(<RunPicker label="B" id="pick-b" groups={[]} value={null} disabled onChange={() => {}} />);
    const select = screen.getByRole("combobox", { name: "B" });
    expect(select).toBeDisabled();
    expect(select).toHaveValue("");
  });
});

describe("U2 DeltaTable", () => {
  test("a table with scoped headers, signed deltas and the footnote", () => {
    const { rows, footnotes } = deltaRows(fromCompare(wireCompare()));
    render(<DeltaTable rows={rows} footnotes={footnotes} />);
    const table = screen.getByRole("table", { name: "Metrics" });
    expect(within(table).getAllByRole("columnheader").map((h) => [h.textContent, h.getAttribute("scope")])).toEqual([
      ["Metric", "col"],
      ["A", "col"],
      ["B", "col"],
      ["B \u2212 A", "col"],
    ]);
    const recall1 = screen.getByRole("rowheader", { name: "Recall@1" });
    expect(recall1).toHaveAttribute("scope", "row");
    expect(recall1.closest("tr")).toHaveTextContent("Recall@10.5240.381\u22120.143");
    expect(screen.getByRole("rowheader", { name: "Latency p50" }).closest("tr")).toHaveTextContent("+58 ms");
    expect(screen.getByRole("rowheader", { name: "Time to index" }).closest("tr")).toHaveTextContent("255.6 s——");
    expect(screen.getByText("— not available: run #8 was already indexed, so it has no time to index.")).toBeInTheDocument();
  });

  test("9-row skeleton while loading", () => {
    render(<DeltaTable rows={null} footnotes={[]} />);
    expect(screen.queryByRole("table")).toBeNull();
    expect(screen.getByTestId("deltas-loading").children).toHaveLength(9);
  });
});

describe("U3 McNemarCard", () => {
  const m = { k: 5, nQuestions: 21, aOnly: 0, bOnly: 6, discordant: 6, pValue: 0.03125 };

  test("significant: title, stats line and the counts sentence", () => {
    render(<McNemarCard mcnemar={m} absentReason={null} />);
    expect(screen.getByRole("region", { name: "Recall@5 (Hit@5) · exact McNemar" })).toBeInTheDocument();
    expect(screen.getByText("p = 0.031   n = 21   discordant 6 (A only 0, B only 6)", { normalizer: (t) => t })).toBeInTheDocument();
    expect(screen.getByText("A and B differ at Recall@5 (p < 0.05): B hits 6 questions A misses; A hits 0 that B misses.")).toBeInTheDocument();
  });

  test("not significant", () => {
    render(<McNemarCard mcnemar={{ ...m, aOnly: 2, bOnly: 2, discordant: 4, pValue: 1 }} absentReason={null} />);
    expect(screen.getByText("No significant difference at Recall@5.")).toBeInTheDocument();
  });

  test("absent: the reason verbatim", () => {
    render(<McNemarCard mcnemar={null} absentReason="primary k 5 not scored at k = 3" />);
    expect(screen.getByText("primary k 5 not scored at k = 3")).toBeInTheDocument();
    expect(screen.queryByText(/^p =/)).toBeNull();
  });
});

describe("U4 FlipList", () => {
  const ROWS: FlipRow[] = [
    { id: "q-0004", text: "How do I drain a node?", rank: "rank 4", accessibleName: "q-0004, How do I drain a node?, hit by A at rank 4" },
    { id: "q-0015", text: "Where is the TLS config?", rank: "rank 5", accessibleName: "q-0015, Where is the TLS config?, hit by A at rank 5" },
    { id: "q-0021", text: "\u0645\u0627 \u0647\u0648", rank: "—", accessibleName: "q-0021, \u0645\u0627 \u0647\u0648, hit by A" },
  ];

  function setup(openId: string | null = null) {
    const onOpen = vi.fn();
    const onEscape = vi.fn();
    const props = { label: "A only", rows: ROWS, emptyText: "None at k = 5.", onOpen, onEscape, focusRequest: null };
    const view = render(<FlipList idPrefix="flip-a" openId={openId} {...props} />);
    return { onOpen, onEscape, props, view, user: userEvent.setup(), list: screen.getByRole("listbox", { name: "A only" }) };
  }

  test("one tab stop; arrows, Home and End move; Enter and click open; dir auto", async () => {
    const { onOpen, user, list } = setup();
    expect(list).toHaveAttribute("tabindex", "0");
    expect(screen.getByText("\u0645\u0627 \u0647\u0648")).toHaveAttribute("dir", "auto");
    expect(screen.getByRole("option", { name: "q-0004, How do I drain a node?, hit by A at rank 4" })).toHaveTextContent("rank 4");
    await user.tab();
    expect(list).toHaveAttribute("aria-activedescendant", "flip-a-0");
    await user.keyboard("{ArrowDown}{Enter}");
    expect(onOpen).toHaveBeenLastCalledWith("q-0015");
    await user.keyboard("{End}");
    expect(list).toHaveAttribute("aria-activedescendant", "flip-a-2");
    await user.keyboard("{Home}");
    expect(list).toHaveAttribute("aria-activedescendant", "flip-a-0");
    await user.click(screen.getByRole("option", { name: /^q-0021/ }));
    expect(onOpen).toHaveBeenLastCalledWith("q-0021");
  });

  test("the open row is selected; Escape asks to close only when one is open", async () => {
    const { onEscape, props, view, user, list } = setup();
    list.focus();
    await user.keyboard("{Escape}");
    expect(onEscape).not.toHaveBeenCalled();
    view.rerender(<FlipList idPrefix="flip-a" openId="q-0015" {...props} />);
    expect(screen.getByRole("option", { name: /^q-0015/ })).toHaveAttribute("aria-selected", "true");
    expect(screen.getByRole("option", { name: /^q-0004/ })).toHaveAttribute("aria-selected", "false");
    await user.keyboard("{Escape}");
    expect(onEscape).toHaveBeenCalledTimes(1);
  });

  test("two lists on one page have distinct option ids", () => {
    const props = { rows: ROWS, emptyText: "", openId: null, onOpen: () => {}, onEscape: () => {}, focusRequest: null };
    render(
      <>
        <FlipList idPrefix="flip-a" label="A only" {...props} />
        <FlipList idPrefix="flip-b" label="B only" {...props} />
      </>,
    );
    const ids = screen.getAllByRole("option").map((o) => o.id);
    expect(new Set(ids).size).toBe(ids.length);
  });

  test("a focus request focuses the list with that row active", () => {
    const { props, view, list } = setup();
    act(() => view.rerender(<FlipList idPrefix="flip-a" openId={null} {...props} focusRequest={{ id: "q-0021", n: 1 }} />));
    expect(list).toHaveFocus();
    expect(list).toHaveAttribute("aria-activedescendant", "flip-a-2");
  });

  test("empty: the text instead of a listbox", () => {
    render(<FlipList idPrefix="flip-b" label="B only" rows={[]} emptyText="None at k = 10." openId={null} onOpen={() => {}} onEscape={() => {}} focusRequest={null} />);
    expect(screen.queryByRole("listbox")).toBeNull();
    expect(screen.getByText("None at k = 10.")).toBeInTheDocument();
  });
});
