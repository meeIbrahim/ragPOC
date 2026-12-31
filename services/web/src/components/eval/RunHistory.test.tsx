import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, test, vi } from "vitest";
import { fromRunList } from "../../api/evalTypes";
import { EVAL_T0, runsBody, wireRunListItem } from "../../test/evalFixtures";
import { RunHistory } from "./RunHistory";
import { toHistoryRow } from "./historyRowModel";

const rows = (shownId: number) =>
  fromRunList(
    runsBody([
      wireRunListItem({ id: 9, status: "COLLECTING", headline_metrics: null, finished_at: null }),
      wireRunListItem({ id: 7 }),
      wireRunListItem({ id: 5, status: "FAILED", failure_reason: "recipe unreachable", headline_metrics: null }),
    ]),
  ).map((r) => toHistoryRow(r, shownId, EVAL_T0));

describe("RunHistory listbox (U5)", () => {
  test("one tab stop, named options, the shown row selected", () => {
    render(<RunHistory rows={rows(7)} onSelect={() => {}} />);
    const list = screen.getByRole("listbox", { name: "Runs" });
    expect(list).toHaveAttribute("tabindex", "0");
    const options = screen.getAllByRole("option");
    expect(options).toHaveLength(3);
    options.forEach((o) => expect(o).not.toHaveAttribute("tabindex"));
    expect(screen.getByRole("option", { name: /^Run 7, complete/ })).toHaveAttribute("aria-selected", "true");
    expect(screen.getByRole("option", { name: /^Run 9, running: collecting/ })).toHaveAttribute("aria-selected", "false");
    expect(screen.getByRole("option", { name: /^Run 7/ })).toHaveTextContent("shown");
  });

  test("arrows, Home and End move the active option; Enter, Space and click select", async () => {
    const onSelect = vi.fn();
    const user = userEvent.setup();
    render(<RunHistory rows={rows(7)} onSelect={onSelect} />);
    const list = screen.getByRole("listbox", { name: "Runs" });
    await user.tab();
    expect(list).toHaveFocus();
    expect(list).toHaveAttribute("aria-activedescendant", "run-opt-1");
    await user.keyboard("{ArrowDown}");
    expect(list).toHaveAttribute("aria-activedescendant", "run-opt-2");
    await user.keyboard("{Enter}");
    expect(onSelect).toHaveBeenLastCalledWith(5);
    await user.keyboard("{Home}");
    expect(list).toHaveAttribute("aria-activedescendant", "run-opt-0");
    await user.keyboard(" ");
    expect(onSelect).toHaveBeenLastCalledWith(9);
    await user.keyboard("{End}{ArrowUp}");
    expect(list).toHaveAttribute("aria-activedescendant", "run-opt-1");
    await user.click(screen.getByRole("option", { name: /^Run 5/ }));
    expect(onSelect).toHaveBeenLastCalledWith(5);
  });
});
