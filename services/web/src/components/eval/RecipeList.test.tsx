import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, test, vi } from "vitest";
import { fromRecipes } from "../../api/evalTypes";
import { EVAL_T0, recipesBody, wireHistoryRecipe, wireRecipe } from "../../test/evalFixtures";
import { RecipeList } from "./RecipeList";
import { toRecipeRow } from "./recipeRowModel";

const view = fromRecipes(
  recipesBody([
    wireRecipe(),
    wireRecipe({ name: "recipe-b", reachable: false, fingerprint: null, latest_complete_run: null }),
    wireHistoryRecipe(),
  ]),
);
const rows = view.recipes.map((r) => toRecipeRow(r, view.currentGoldenVersion, EVAL_T0));

function setup(selected: string | null = "recipe-a") {
  const onSelect = vi.fn();
  render(<RecipeList rows={rows} selected={selected} onSelect={onSelect} />);
  return { onSelect, user: userEvent.setup() };
}

const listbox = () => screen.getByRole("listbox", { name: "Recipes" });

describe("RecipeList (eval-ui-recipes A6)", () => {
  test("L1 a single-select listbox, one tab stop, named options, one selected", () => {
    setup();
    const list = listbox();
    expect(list).toHaveAttribute("tabindex", "0");
    expect(list).not.toHaveAttribute("aria-multiselectable");
    const options = within(list).getAllByRole("option");
    expect(options.map((o) => o.getAttribute("aria-label"))).toEqual(rows.map((r) => r.accessibleName));
    expect(options.map((o) => o.getAttribute("aria-selected"))).toEqual(["true", "false", "false"]);
    expect(options.every((o) => !o.hasAttribute("tabindex")), "rows are not tab stops").toBe(true);
    expect(within(options[0]!).getByText("Reachable")).toBeInTheDocument();
    expect(within(options[1]!).getByText("Unreachable")).toBeInTheDocument();
    expect(within(options[2]!).getByText("Not configured")).toBeInTheDocument();
  });

  test("L2 arrows, Home and End move the active row; Enter, Space and click select", async () => {
    const { onSelect, user } = setup();
    const list = listbox();
    const ids = within(list).getAllByRole("option").map((o) => o.id);
    list.focus();
    expect(list).toHaveAttribute("aria-activedescendant", ids[0]);
    await user.keyboard("{ArrowDown}");
    expect(list).toHaveAttribute("aria-activedescendant", ids[1]);
    await user.keyboard("{Enter}");
    expect(onSelect).toHaveBeenLastCalledWith("recipe-b");
    await user.keyboard("{End}");
    expect(list).toHaveAttribute("aria-activedescendant", ids[2]);
    await user.keyboard(" ");
    expect(onSelect).toHaveBeenLastCalledWith("recipe-old");
    await user.keyboard("{ArrowDown}");
    expect(list, "stops at the end").toHaveAttribute("aria-activedescendant", ids[2]);
    await user.keyboard("{Home}{ArrowUp}");
    expect(list).toHaveAttribute("aria-activedescendant", ids[0]);
    await user.click(screen.getByRole("option", { name: /^recipe-b,/ }));
    expect(onSelect).toHaveBeenLastCalledWith("recipe-b");
  });

  test("L2b the active row starts on the selected row", () => {
    setup("recipe-old");
    const list = listbox();
    const selected = screen.getByRole("option", { selected: true });
    expect(list).toHaveAttribute("aria-activedescendant", selected.id);
  });

  test("L3 history-only rows sit in a group labelled Not configured; arrows walk into it", async () => {
    const { user } = setup();
    const list = listbox();
    const group = within(list).getByRole("group", { name: "Not configured" });
    expect(group.parentElement).toHaveAttribute("role", "presentation");
    expect(group.parentElement?.parentElement).toBe(list);
    const inGroup = within(group).getAllByRole("option");
    expect(inGroup.map((o) => o.getAttribute("aria-label"))).toEqual([rows[2]?.accessibleName]);
    list.focus();
    await user.keyboard("{ArrowDown}{ArrowDown}");
    expect(list).toHaveAttribute("aria-activedescendant", inGroup[0]?.id);
  });

  test("L4 the active row follows its name when a refresh reorders rows (PD7)", async () => {
    const onSelect = vi.fn();
    const user = userEvent.setup();
    const { rerender } = render(<RecipeList rows={rows} selected="recipe-a" onSelect={onSelect} />);
    const list = listbox();
    list.focus();
    await user.keyboard("{ArrowDown}");
    expect(screen.getByRole("option", { name: /^recipe-b,/ }).id).toBe(list.getAttribute("aria-activedescendant"));
    const [a, b, old] = rows;
    if (!a || !b || !old) {
      throw new Error("fixture rows missing");
    }
    rerender(<RecipeList rows={[b, a, old]} selected="recipe-a" onSelect={onSelect} />);
    expect(screen.getByRole("option", { name: /^recipe-b,/ }).id).toBe(list.getAttribute("aria-activedescendant"));
    await user.keyboard("{Enter}");
    expect(onSelect).toHaveBeenLastCalledWith("recipe-b");
  });

  test("L3b no divider when every recipe is configured", () => {
    render(<RecipeList rows={rows.slice(0, 2)} selected={null} onSelect={() => {}} />);
    expect(Array.from(listbox().children).every((li) => li.getAttribute("role") === "option")).toBe(true);
    expect(screen.queryByRole("group")).toBeNull();
  });
});
