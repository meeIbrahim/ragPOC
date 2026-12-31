import { useEffect, useRef, type KeyboardEvent } from "react";
import { useListboxNav } from "../../hooks/useListboxNav";
import type { FlipRow } from "./compareModel";
import styles from "./FlipList.module.css";

interface Props {
  /** Unique per list on the page ("flip-a", "flip-b"): option ids drive aria-activedescendant (PD6). */
  idPrefix: string;
  /** The listbox name, "A only" or "B only". */
  label: string;
  rows: FlipRow[];
  /** Shown instead of the listbox when this column is empty. */
  emptyText: string;
  /** The flip open in the drawer: selected, with the amber bar. */
  openId: string | null;
  onOpen: (id: string) => void;
  /** Escape while a flip is open. */
  onEscape: () => void;
  /** Bumping `n` makes `id` active and focuses the list: focus return when the drawer closes. */
  focusRequest: { id: string; n: number } | null;
}

/** One S4 flip column (design §6.1, §7; eval-ui-compare A9, PD6): a single-select listbox. */
export function FlipList({ idPrefix, label, rows, emptyText, openId, onOpen, onEscape, focusRequest }: Props) {
  const listRef = useRef<HTMLUListElement>(null);
  const handledN = useRef(focusRequest?.n);
  const optionId = (i: number) => `${idPrefix}-${i}`;
  const keys = rows.map((r) => r.id);
  const nav = useListboxNav(keys, openId, onOpen, optionId);
  const { activate } = nav;

  // Drawer Previous / Next change openId: the active row and the bar move together.
  useEffect(() => {
    if (openId !== null) {
      activate(openId);
      document.getElementById(`${idPrefix}-${keys.indexOf(openId)}`)?.scrollIntoView({ block: "nearest" });
    }
    // Runs on openId only: keys is a new array every render.
  }, [openId, activate]);

  const requestN = focusRequest?.n;
  useEffect(() => {
    if (focusRequest && focusRequest.n !== handledN.current) {
      handledN.current = focusRequest.n;
      activate(focusRequest.id);
      listRef.current?.focus();
    }
    // Runs on a new request number only.
  }, [requestN]);

  if (rows.length === 0) {
    return <p className={styles.empty}>{emptyText}</p>;
  }

  const onKeyDown = (e: KeyboardEvent<HTMLUListElement>) => {
    if (e.key === "Escape" && openId !== null) {
      e.preventDefault();
      onEscape();
      return;
    }
    nav.onKeyDown(e);
  };

  return (
    <ul
      ref={listRef}
      role="listbox"
      aria-label={label}
      aria-activedescendant={optionId(nav.current)}
      tabIndex={0}
      className={styles.list}
      onKeyDown={onKeyDown}
      onFocus={nav.onFocus}
      onBlur={nav.onBlur}
    >
      {rows.map((r, i) => {
        const open = r.id === openId;
        const classes = [styles.row, open && styles.open, nav.focused && i === nav.current && styles.active].filter(Boolean).join(" ");
        return (
          <li
            key={r.id}
            id={optionId(i)}
            role="option"
            aria-label={r.accessibleName}
            aria-selected={open}
            className={classes}
            onClick={() => {
              activate(r.id);
              onOpen(r.id);
            }}
          >
            <span className={styles.id}>{r.id}</span>
            <span className={styles.text} dir="auto">
              {r.text}
            </span>
            <span className={styles.rank}>{r.rank}</span>
          </li>
        );
      })}
    </ul>
  );
}
