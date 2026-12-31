import { useEffect, useRef, type KeyboardEvent } from "react";
import { useListboxNav } from "../../hooks/useListboxNav";
import { OutcomeIcon } from "./OutcomeIcon";
import type { QuestionRowModel } from "./questionModel";
import styles from "./QuestionList.module.css";

interface Props {
  rows: QuestionRowModel[];
  /** The question open in the drawer: selected, with the amber bar. */
  openId: string | null;
  onOpen: (id: string) => void;
  /** Escape while a question is open (spec A6). */
  onEscape: () => void;
  /** Bumping `n` makes `id` active and focuses the list: focus return when the drawer closes (PD9). */
  focusRequest: { id: string; n: number } | null;
}

const optionId = (i: number) => `q-opt-${i}`;

/** S2 questions (design §4.4; eval-ui-questions A5, PD7): a single-select listbox like S1. */
export function QuestionList({ rows, openId, onOpen, onEscape, focusRequest }: Props) {
  const listRef = useRef<HTMLUListElement>(null);
  // Seeded on mount: a request made before this list mounted (another run's list) is not replayed.
  const handledN = useRef(focusRequest?.n);
  const keys = rows.map((r) => r.id);
  const nav = useListboxNav(keys, openId, onOpen, optionId);
  const { activate } = nav;

  // Drawer Previous / Next change openId: the active row and the bar move together (PD7).
  useEffect(() => {
    if (openId !== null) {
      activate(openId);
      document.getElementById(optionId(keys.indexOf(openId)))?.scrollIntoView({ block: "nearest" });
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
    // Runs on a new request number only, not on every render with the same request.
  }, [requestN]);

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
      aria-label="Questions"
      aria-activedescendant={rows.length > 0 ? optionId(nav.current) : undefined}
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
            <OutcomeIcon kind={r.icon} />
            <span className={styles.id}>{r.id}</span>
            <span className={styles.text} dir="auto">
              {r.text}
            </span>
            <span className={styles.word}>{r.word}</span>
          </li>
        );
      })}
    </ul>
  );
}
