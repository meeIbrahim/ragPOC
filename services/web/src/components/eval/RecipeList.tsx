import { useListboxNav } from "../../hooks/useListboxNav";
import { RecipeRow } from "./RecipeRow";
import type { RecipeRowModel } from "./recipeRowModel";
import styles from "./RecipeList.module.css";

interface Props {
  rows: RecipeRowModel[];
  selected: string | null;
  onSelect: (name: string) => void;
}

const optionId = (i: number) => `recipe-opt-${i}`;

/**
 * Single-select listbox (design §3.1, web-ui.md 3.2): one tab stop, roving focus through
 * aria-activedescendant. Option ids go by index (names may hold any character); the active row is
 * tracked by name through useListboxNav, so a refresh that reorders rows keeps it (plan PD7, PD8).
 */
export function RecipeList({ rows, selected, onSelect }: Props) {
  const nav = useListboxNav(rows.map((r) => r.name), selected, onSelect, optionId);
  const current = nav.current;
  const activeRow = rows[current];

  const row = (r: RecipeRowModel, i: number) => (
    <RecipeRow
      key={r.name}
      id={optionId(i)}
      row={r}
      selected={r.name === selected}
      active={nav.focused && i === current}
      onActivate={() => {
        nav.activate(r.name);
        onSelect(r.name);
      }}
    />
  );

  // API order puts history-only recipes last (configured first, in config order). They go in a
  // group, the only non-option child a listbox allows (review round 1); indexes stay global.
  const split = rows.findIndex((r) => !r.configured);
  const configured = split < 0 ? rows : rows.slice(0, split);
  const history = split < 0 ? [] : rows.slice(split);

  return (
    <ul
      role="listbox"
      aria-label="Recipes"
      aria-activedescendant={activeRow ? optionId(current) : undefined}
      tabIndex={0}
      className={styles.list}
      onKeyDown={nav.onKeyDown}
      onFocus={nav.onFocus}
      onBlur={nav.onBlur}
    >
      {configured.map((r, i) => row(r, i))}
      {history.length > 0 && (
        <li role="presentation">
          <div aria-hidden="true" className={styles.divider}>
            Not configured
          </div>
          <ul role="group" aria-label="Not configured" className={styles.list}>
            {history.map((r, i) => row(r, split + i))}
          </ul>
        </li>
      )}
    </ul>
  );
}
