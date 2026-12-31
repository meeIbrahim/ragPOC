import { useLayoutEffect, useRef, useState } from "react";
import type { RetrievedContext } from "../../api/evalTypes";
import { fixed } from "../../lib/format";
import { shortId } from "../../lib/shortId";
import { TITLE_MAX_CHARS } from "../../limits";
import { Button } from "../ui/Button";
import { middleTruncate } from "./questionModel";
import { splitSpans } from "./spans";
import styles from "./ChunkCard.module.css";

interface Props {
  chunk: RetrievedContext;
  /** Ranked past k: plain text is muted (design §5). */
  beyond: boolean;
}

/**
 * One retrieved chunk in the drawer (design §5, §7; eval-ui-questions A8, PD10). Matched evidence is
 * underlined with <mark>; the text clamps to 6 lines with "Show more" when it overflows.
 */
export function ChunkCard({ chunk, beyond }: Props) {
  const textRef = useRef<HTMLParagraphElement>(null);
  const [expanded, setExpanded] = useState(false);
  const [overflows, setOverflows] = useState(false);

  useLayoutEffect(() => {
    const el = textRef.current;
    if (el && !expanded) {
      setOverflows(el.scrollHeight > el.clientHeight);
    }
  }, [chunk.text, expanded]);

  const hash = chunk.docHash ? shortId(chunk.docHash) : null;
  const long = chunk.title !== null && chunk.title.length > TITLE_MAX_CHARS;
  let firstMark = true;

  return (
    <article className={beyond ? `${styles.card} ${styles.beyond}` : styles.card}>
      <header className={styles.header}>
        <span className={styles.rank}>{chunk.rank ?? ""}</span>
        {chunk.title !== null ? (
          <span className={styles.title} dir="auto">
            {long ? middleTruncate(chunk.title, TITLE_MAX_CHARS) : chunk.title}
          </span>
        ) : (
          <span className={hash ? styles.hash : styles.title}>{hash ?? "Untitled document"}</span>
        )}
        <span className={styles.score}>{fixed(chunk.score, 4)}</span>
      </header>
      {long && (
        <p className={styles.fullTitle} dir="auto">
          {hash ? `${chunk.title} · ${hash}` : chunk.title}
        </p>
      )}
      <p ref={textRef} className={expanded ? styles.text : `${styles.text} ${styles.clamped}`} dir="auto">
        {splitSpans(chunk.text, chunk.matchedSpans).map((seg, i) => {
          if (!seg.matched) {
            return <span key={i}>{seg.text}</span>;
          }
          const prefix = firstMark;
          firstMark = false;
          return (
            <mark key={i} className={styles.match}>
              {prefix && <span className="visually-hidden">matched evidence: </span>}
              {seg.text}
            </mark>
          );
        })}
      </p>
      {(overflows || expanded) && (
        <Button variant="ghost" className={styles.more} aria-expanded={expanded} onClick={() => setExpanded((e) => !e)}>
          {expanded ? "Show less" : "Show more"}
        </Button>
      )}
    </article>
  );
}
