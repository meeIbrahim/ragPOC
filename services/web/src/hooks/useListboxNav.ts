import { useState, type KeyboardEvent } from "react";

export interface ListboxNav {
  /** Index of the active (keyboard-highlighted) item. */
  current: number;
  /** True while the listbox has focus, so the active item shows its highlight. */
  focused: boolean;
  onKeyDown: (e: KeyboardEvent<HTMLElement>) => void;
  onFocus: () => void;
  onBlur: () => void;
  /** Click on an item: it becomes active, then the caller selects it. */
  activate: (key: string) => void;
}

/**
 * Single-select listbox keyboard handling (design §3.1, web-ui.md 3.2), shared by the recipe list
 * and the run history (eval-ui-run-control PD10). The active item is tracked by key, so a refresh
 * that reorders items keeps it; it falls back to the selected item, then the first. Up/Down/Home/End
 * move, Enter and Space choose. `optionId(i)` must be the DOM id of item i, for scrollIntoView.
 */
export function useListboxNav(
  keys: string[],
  selected: string | null,
  onChoose: (key: string) => void,
  optionId: (i: number) => string,
): ListboxNav {
  const [activeKey, setActiveKey] = useState<string | null>(null);
  const [focused, setFocused] = useState(false);

  const fromActive = activeKey === null ? -1 : keys.indexOf(activeKey);
  const fromSelected = selected === null ? -1 : keys.indexOf(selected);
  const current = fromActive >= 0 ? fromActive : fromSelected >= 0 ? fromSelected : 0;

  const move = (i: number) => {
    const index = Math.max(0, Math.min(keys.length - 1, i));
    const key = keys[index];
    if (key !== undefined) {
      setActiveKey(key);
      document.getElementById(optionId(index))?.scrollIntoView({ block: "nearest" });
    }
  };

  const onKeyDown = (e: KeyboardEvent<HTMLElement>) => {
    const choose = () => {
      const key = keys[current];
      if (key !== undefined) {
        onChoose(key);
      }
    };
    const actions: Record<string, () => void> = {
      ArrowDown: () => move(current + 1),
      ArrowUp: () => move(current - 1),
      Home: () => move(0),
      End: () => move(keys.length - 1),
      Enter: choose,
      " ": choose,
    };
    const action = actions[e.key];
    if (action && e.target === e.currentTarget) {
      e.preventDefault();
      action();
    }
  };

  return {
    current,
    focused,
    onKeyDown,
    onFocus: () => setFocused(true),
    onBlur: () => setFocused(false),
    activate: setActiveKey,
  };
}
