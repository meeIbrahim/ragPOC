import { Fragment, useState, type KeyboardEvent } from "react";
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
 * tracked by name, so a refresh that reorders rows keeps it (plan PD7, PD8).
 */
export function RecipeList({ rows, selected, onSelect }: Props) {
  const [activeName, setActiveName] = useState<string | null>(null);
  const [focused, setFocused] = useState(false);

  const find = (name: string | null) => (name === null ? -1 : rows.findIndex((r) => r.name === name));
  const fromActive = find(activeName);
  const fromSelected = find(selected);
  const current = fromActive >= 0 ? fromActive : fromSelected >= 0 ? fromSelected : 0;
  const activeRow = rows[current];

  const move = (i: number) => {
    const index = Math.max(0, Math.min(rows.length - 1, i));
    const row = rows[index];
    if (row) {
      setActiveName(row.name);
      document.getElementById(optionId(index))?.scrollIntoView({ block: "nearest" });
    }
  };

  const onKeyDown = (e: KeyboardEvent<HTMLUListElement>) => {
    const choose = () => activeRow && onSelect(activeRow.name);
    const keys: Record<string, () => void> = {
      ArrowDown: () => move(current + 1),
      ArrowUp: () => move(current - 1),
      Home: () => move(0),
      End: () => move(rows.length - 1),
      Enter: choose,
      " ": choose,
    };
    const action = keys[e.key];
    if (action && e.target === e.currentTarget) {
      e.preventDefault();
      action();
    }
  };

  const firstHistory = rows.findIndex((r) => !r.configured);

  return (
    <ul
      role="listbox"
      aria-label="Recipes"
      aria-activedescendant={activeRow ? optionId(current) : undefined}
      tabIndex={0}
      className={styles.list}
      onKeyDown={onKeyDown}
      onFocus={() => setFocused(true)}
      onBlur={() => setFocused(false)}
    >
      {rows.map((row, i) => (
        <Fragment key={row.name}>
          {i === firstHistory && (
            <li role="presentation" className={styles.divider}>
              Not configured
            </li>
          )}
          <RecipeRow
            id={optionId(i)}
            row={row}
            selected={row.name === selected}
            active={focused && i === current}
            onActivate={() => {
              setActiveName(row.name);
              onSelect(row.name);
            }}
          />
        </Fragment>
      ))}
    </ul>
  );
}
