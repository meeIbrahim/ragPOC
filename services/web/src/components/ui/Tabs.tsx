import { useRef, type KeyboardEvent } from "react";
import styles from "./Tabs.module.css";

export interface TabItem {
  id: string;
  label: string;
}

export const tabId = (id: string) => `tab-${id}`;
export const panelId = (id: string) => `panel-${id}`;

/**
 * WAI-ARIA tabs with automatic activation (design §2.1, §7): one tab stop, Left/Right move and
 * select with wrap, Home/End jump. The panels are the caller's; give each id panelId(tab.id),
 * role="tabpanel" and aria-labelledby tabId(tab.id).
 */
export function Tabs({
  label,
  tabs,
  selected,
  onSelect,
}: {
  label: string;
  tabs: TabItem[];
  selected: string;
  onSelect: (id: string) => void;
}) {
  const refs = useRef(new Map<string, HTMLButtonElement>());

  const choose = (id: string) => {
    if (id !== selected) {
      onSelect(id);
    }
  };

  const onKeyDown = (e: KeyboardEvent<HTMLDivElement>) => {
    const at = tabs.findIndex((t) => t.id === selected);
    let next: number;
    switch (e.key) {
      case "ArrowRight":
        next = (at + 1) % tabs.length;
        break;
      case "ArrowLeft":
        next = (at - 1 + tabs.length) % tabs.length;
        break;
      case "Home":
        next = 0;
        break;
      case "End":
        next = tabs.length - 1;
        break;
      default:
        return;
    }
    e.preventDefault();
    const target = tabs[next];
    if (target) {
      refs.current.get(target.id)?.focus();
      choose(target.id);
    }
  };

  return (
    <div role="tablist" aria-label={label} className={styles.list} onKeyDown={onKeyDown}>
      {tabs.map((t) => {
        const isSelected = t.id === selected;
        return (
          <button
            key={t.id}
            ref={(el) => {
              if (el) {
                refs.current.set(t.id, el);
              } else {
                refs.current.delete(t.id);
              }
            }}
            type="button"
            role="tab"
            id={tabId(t.id)}
            aria-controls={panelId(t.id)}
            aria-selected={isSelected}
            tabIndex={isSelected ? 0 : -1}
            className={styles.tab}
            onClick={() => choose(t.id)}
          >
            {t.label}
          </button>
        );
      })}
    </div>
  );
}
