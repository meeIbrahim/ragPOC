import { useListboxNav } from "../../hooks/useListboxNav";
import { StatusBadge } from "../ui/StatusBadge";
import type { HistoryRowModel } from "./historyRowModel";
import styles from "./RunHistory.module.css";

interface Props {
  rows: HistoryRowModel[];
  onSelect: (id: number) => void;
}

const optionId = (i: number) => `run-opt-${i}`;

/**
 * S2 history (design §4.1, spec A7): a single-select listbox like S1. The shown run is the
 * selected option, marked by a raised background and the word "shown", with no amber bar.
 */
export function RunHistory({ rows, onSelect }: Props) {
  const keys = rows.map((r) => String(r.id));
  const shown = rows.find((r) => r.shown);
  const choose = (key: string) => {
    const id = Number(key);
    if (Number.isInteger(id)) {
      onSelect(id);
    }
  };
  const nav = useListboxNav(keys, shown ? String(shown.id) : null, choose, optionId);

  return (
    <ul
      role="listbox"
      aria-label="Runs"
      aria-activedescendant={rows.length > 0 ? optionId(nav.current) : undefined}
      tabIndex={0}
      className={styles.list}
      onKeyDown={nav.onKeyDown}
      onFocus={nav.onFocus}
      onBlur={nav.onBlur}
    >
      {rows.map((r, i) => {
        const classes = [styles.row, r.shown && styles.shown, nav.focused && i === nav.current && styles.active].filter(Boolean).join(" ");
        return (
          <li
            key={keys[i]}
            id={optionId(i)}
            role="option"
            aria-label={r.accessibleName}
            aria-selected={r.shown}
            className={classes}
            onClick={() => {
              nav.activate(String(r.id));
              choose(String(r.id));
            }}
          >
            <span className={styles.label}>{r.label}</span>
            <span className={styles.badge}>
              <StatusBadge status={r.badge.status} label={r.badge.label} />
            </span>
            <span className={styles.time}>{r.time ?? ""}</span>
            <span className={r.reasonText ? styles.reason : styles.metrics} title={r.reasonText ?? undefined}>
              {r.metricsText ?? r.reasonText ?? ""}
            </span>
            <span className={styles.shownWord}>{r.shown ? "shown" : ""}</span>
          </li>
        );
      })}
    </ul>
  );
}
