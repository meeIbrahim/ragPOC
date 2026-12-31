import { act, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, test, vi } from "vitest";
import type { QuestionRowModel } from "./questionModel";
import { QuestionList } from "./QuestionList";

// Spec U3 (eval-ui-questions A5, PD7, PD9).

const ROWS: QuestionRowModel[] = [
  { id: "q-0003", icon: "hit", word: "rank 1", text: "What is the default grace period?", accessibleName: "q-0003, What is the default grace period?, hit at rank 1" },
  { id: "q-0011", icon: "miss", word: "miss", text: "Which flag disables the borrow checker?", accessibleName: "q-0011, Which flag disables the borrow checker?, miss at k 5" },
  { id: "q-0019", icon: "excluded", word: "excluded", text: "What is the boiling point of mercury on Mars?", accessibleName: "q-0019, What is the boiling point of mercury on Mars?, excluded" },
];

function setup(openId: string | null = null) {
  const onOpen = vi.fn();
  const onEscape = vi.fn();
  const user = userEvent.setup();
  const view = render(<QuestionList rows={ROWS} openId={openId} onOpen={onOpen} onEscape={onEscape} focusRequest={null} />);
  return { onOpen, onEscape, user, view, list: screen.getByRole("listbox", { name: "Questions" }) };
}

describe("QuestionList", () => {
  test("U3 one tab stop; arrows, Home and End move the active option; Enter and Space open", async () => {
    const { onOpen, user, list } = setup();
    expect(list).toHaveAttribute("tabindex", "0");
    expect(screen.getAllByRole("option").every((o) => !o.hasAttribute("tabindex"))).toBe(true);
    expect(screen.getByRole("option", { name: /^q-0003/ })).toHaveTextContent("What is the default grace period?");
    expect(screen.getByText("What is the default grace period?")).toHaveAttribute("dir", "auto");

    await user.tab();
    expect(list).toHaveFocus();
    expect(list).toHaveAttribute("aria-activedescendant", "q-opt-0");
    await user.keyboard("{ArrowDown}");
    expect(list).toHaveAttribute("aria-activedescendant", "q-opt-1");
    await user.keyboard("{Enter}");
    expect(onOpen).toHaveBeenLastCalledWith("q-0011");
    await user.keyboard("{End}");
    expect(list).toHaveAttribute("aria-activedescendant", "q-opt-2");
    await user.keyboard(" ");
    expect(onOpen).toHaveBeenLastCalledWith("q-0019");
    await user.keyboard("{Home}{ArrowUp}");
    expect(list).toHaveAttribute("aria-activedescendant", "q-opt-0");
  });

  test("U3 click opens; the open row is selected and becomes active; Escape asks to close only when one is open", async () => {
    const { onOpen, onEscape, user, view, list } = setup();
    await user.click(screen.getByRole("option", { name: /^q-0011/ }));
    expect(onOpen).toHaveBeenLastCalledWith("q-0011");
    await user.keyboard("{Escape}");
    expect(onEscape).not.toHaveBeenCalled();

    view.rerender(<QuestionList rows={ROWS} openId="q-0019" onOpen={onOpen} onEscape={onEscape} focusRequest={null} />);
    expect(screen.getByRole("option", { name: /^q-0019/ })).toHaveAttribute("aria-selected", "true");
    expect(screen.getByRole("option", { name: /^q-0011/ })).toHaveAttribute("aria-selected", "false");
    expect(list).toHaveAttribute("aria-activedescendant", "q-opt-2");
    list.focus();
    await user.keyboard("{Escape}");
    expect(onEscape).toHaveBeenCalledTimes(1);
  });

  test("U3 a focus request activates that row and focuses the list", () => {
    const { onOpen, onEscape, view, list } = setup();
    expect(list).not.toHaveFocus();
    act(() => {
      view.rerender(<QuestionList rows={ROWS} openId={null} onOpen={onOpen} onEscape={onEscape} focusRequest={{ id: "q-0011", n: 1 }} />);
    });
    expect(list).toHaveFocus();
    expect(list).toHaveAttribute("aria-activedescendant", "q-opt-1");
  });
});
