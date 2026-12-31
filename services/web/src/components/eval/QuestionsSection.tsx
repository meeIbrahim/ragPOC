import { useId, type Ref } from "react";
import type { RunQuestions } from "../../hooks/useRunQuestions";
import { shortId } from "../../lib/shortId";
import { Button } from "../ui/Button";
import { InlineError } from "../ui/InlineError";
import { Skeleton } from "../ui/Skeleton";
import { toQuestionRow } from "./questionModel";
import { QuestionList } from "./QuestionList";
import styles from "./QuestionsSection.module.css";

const SKELETON_ROWS = 3;

interface Props {
  runId: number;
  questions: RunQuestions;
  /** Scored ks of the payload (the selector's options) and the k in use; null when none scored. */
  ks: number[];
  k: number | null;
  onK: (k: number) => void;
  goldenVersion: string | null;
  openId: string | null;
  onOpen: (id: string) => void;
  onEscape: () => void;
  focusRequest: { id: string; n: number } | null;
  listRef: Ref<HTMLUListElement>;
}

/** S2 Questions (design §4.4; eval-ui-questions A4, A5), between the run card and History. */
export function QuestionsSection({ runId, questions, ks, k, onK, goldenVersion, openId, onOpen, onEscape, focusRequest, listRef }: Props) {
  const titleId = useId();
  const data = questions.data;

  return (
    <section className={styles.section} aria-labelledby={titleId}>
      <div className={styles.header}>
        <h3 id={titleId} className={styles.title}>
          {data ? `Questions (${data.questions.length})` : "Questions"}
        </h3>
        {data && ks.length > 0 && k !== null && (
          <label className={styles.kLabel}>
            hit @
            <select className={styles.kSelect} value={k} onChange={(e) => onK(Number(e.target.value))}>
              {ks.map((n) => (
                <option key={n} value={n}>
                  {n}
                </option>
              ))}
            </select>
          </label>
        )}
      </div>
      {body()}
    </section>
  );

  function body() {
    if (!data) {
      if (questions.error) {
        return (
          <div className={styles.error}>
            <InlineError>Couldn't load questions for run #{runId}.</InlineError>
            <Button variant="secondary" busy={questions.loading} onClick={questions.refresh}>
              Try again
            </Button>
          </div>
        );
      }
      return (
        <div className={styles.loading} data-testid="questions-loading">
          {Array.from({ length: SKELETON_ROWS }, (_, i) => (
            <Skeleton key={i} />
          ))}
        </div>
      );
    }
    if (data.questions.length === 0) {
      return <p className={styles.empty}>This run has no questions.</p>;
    }
    const golden = goldenVersion ? `Golden set ${shortId(goldenVersion)}` : "Golden set";
    return (
      <>
        {!data.goldenAvailable && <p className={styles.note}>{golden} isn't on disk, so question text is hidden. Scores are still shown.</p>}
        <QuestionList
          ref={listRef}
          rows={data.questions.map((q) => toQuestionRow(q, k, data.goldenAvailable))}
          openId={openId}
          onOpen={onOpen}
          onEscape={onEscape}
          focusRequest={focusRequest}
        />
      </>
    );
  }
}
