import { useEffect, useId, useRef, type KeyboardEvent } from "react";
import type { MetricsStatus } from "../../api/evalTypes";
import { useRunQuestions } from "../../hooks/useRunQuestions";
import { Button } from "../ui/Button";
import { ChevronIcon, ChevronLeftIcon, CrossIcon } from "../ui/icons";
import { InlineError } from "../ui/InlineError";
import { Skeleton } from "../ui/Skeleton";
import { ChunkCard } from "./ChunkCard";
import { OutcomeIcon } from "./OutcomeIcon";
import { toDrawer } from "./questionModel";
import styles from "./QuestionDrawer.module.css";

const SKELETON_LINES = 3;
const SKELETON_CHUNKS = 2;
const NOTE_CLASS = { error: styles.noteError, plain: styles.notePlain, muted: styles.noteMuted };

interface Props {
  runId: number;
  questionId: string;
  /** The source list Previous / Next walk; defaults to the payload order. */
  questionIds?: string[];
  /** The selected "hit @" k; null when the run has no scored k. */
  k: number | null;
  goldenVersion: string | null;
  active: boolean;
  metricsStatus?: MetricsStatus;
  onNavigate: (id: string) => void;
  /** Close button and Escape; the caller returns focus to its source row. */
  onClose: (id: string) => void;
}

/**
 * S3 (design §5; eval-ui-questions A6, A7, D1, PD8). Generic: it loads its run's questions itself
 * (from the shared cache when S2 already did), so S4 only passes a run id and its flip list. Not
 * modal: no backdrop, no focus trap.
 */
export function QuestionDrawer({ runId, questionId, questionIds, k, goldenVersion, active, metricsStatus, onNavigate, onClose }: Props) {
  const questions = useRunQuestions(runId, { enabled: true, active, metricsStatus });
  const headingId = useId();
  const headingRef = useRef<HTMLHeadingElement>(null);
  const data = questions.data;
  const entry = data?.questions.find((q) => q.id === questionId);

  useEffect(() => {
    headingRef.current?.focus();
  }, [questionId]);

  if (data && !entry) {
    return null;
  }

  const ids = questionIds ?? data?.questions.map((q) => q.id) ?? [];
  const at = ids.indexOf(questionId);
  const prev = at > 0 ? ids[at - 1] : undefined;
  const next = at >= 0 ? ids[at + 1] : undefined;

  const onKeyDown = (e: KeyboardEvent<HTMLElement>) => {
    if (e.key === "Escape") {
      e.preventDefault();
      onClose(questionId);
    }
  };

  return (
    // Explicit role: an aside inside a sectioning element may not map to complementary (spec A6).
    <aside role="complementary" aria-labelledby={headingId} className={styles.drawer} onKeyDown={onKeyDown}>
      <header className={styles.header}>
        <h3 id={headingId} ref={headingRef} tabIndex={-1} className={styles.heading}>
          {questionId} · run #{runId}
        </h3>
        <div className={styles.buttons}>
          <Button variant="ghost" size="icon" aria-label="Previous question" disabled={prev === undefined} onClick={() => prev && onNavigate(prev)}>
            <ChevronLeftIcon />
          </Button>
          <Button variant="ghost" size="icon" aria-label="Next question" disabled={next === undefined} onClick={() => next && onNavigate(next)}>
            <ChevronIcon />
          </Button>
          <Button variant="ghost" size="icon" aria-label="Close" onClick={() => onClose(questionId)}>
            <CrossIcon />
          </Button>
        </div>
      </header>
      {content()}
    </aside>
  );

  function content() {
    if (!data || !entry) {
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
        <div className={styles.loading} data-testid="drawer-loading">
          {Array.from({ length: SKELETON_LINES }, (_, i) => (
            <Skeleton key={`l${i}`} />
          ))}
          {Array.from({ length: SKELETON_CHUNKS }, (_, i) => (
            <Skeleton key={`c${i}`} className={styles.skeletonChunk} />
          ))}
        </div>
      );
    }
    const model = toDrawer(entry, k, { goldenAvailable: data.goldenAvailable, goldenVersion });
    return (
      <div className={styles.body}>
        <p className={styles.outcome}>
          <OutcomeIcon kind={model.outcome.kind} />
          <span>{model.outcome.text}</span>
        </p>
        {model.question !== null && (
          <p className={styles.question} dir="auto">
            {model.question}
          </p>
        )}
        {model.meta !== null && <p className={styles.meta}>{model.meta}</p>}
        {model.notes.map((n, i) => (
          <p key={i} className={NOTE_CLASS[n.tone]}>
            {n.text}
          </p>
        ))}
        {model.coverage !== null && model.coverage.length > 0 && (
          <div className={styles.coverage}>
            <p className={styles.label}>Evidence coverage</p>
            <p className={styles.cells}>
              {model.coverage.map((c) => (
                <span key={c.k} className={styles.cell}>
                  <span>@{c.k}</span> <span>{c.value}</span>
                </span>
              ))}
            </p>
          </div>
        )}
        {model.groups.map((g) => {
          const id = `${headingId}-${g.beyond ? "beyond" : "within"}`;
          return (
            <section key={g.label} className={styles.group} aria-labelledby={id}>
              <h4 id={id} className={g.beyond ? `${styles.label} ${styles.beyondLabel}` : styles.label}>
                {g.label}
              </h4>
              {g.chunks.map((c, i) => (
                <ChunkCard key={`${questionId}:${c.rank ?? "x"}:${i}`} chunk={c} beyond={g.beyond} />
              ))}
            </section>
          );
        })}
      </div>
    );
  }
}
