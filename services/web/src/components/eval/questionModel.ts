import type { QuestionEntry, QuestionsView, RetrievedContext } from "../../api/evalTypes";
import { DASH, fixed } from "../../lib/format";
import { shortId } from "../../lib/shortId";
import { DEFAULT_HIT_K } from "../../limits";

// Questions list and drawer rules (design §4.4, §5; eval-ui-questions A3, A4, A5, A7, D2). Pure, so
// they are tested without the DOM.

export type OutcomeKind = "error" | "excluded" | "hit" | "miss" | "notScored";

export interface Outcome {
  kind: OutcomeKind;
  /** First hit rank for hits and misses; null otherwise or when the server has none. */
  rank: number | null;
}

/** Checked in order: error, excluded, hit, miss, not scored (spec A3). k is null when nothing is scored. */
export function outcome(entry: QuestionEntry, k: number | null): Outcome {
  if (entry.error !== null) {
    return { kind: "error", rank: null };
  }
  if (entry.excluded === true) {
    return { kind: "excluded", rank: null };
  }
  const hit = k === null ? undefined : entry.scores?.hit[String(k)];
  if (hit === true) {
    return { kind: "hit", rank: entry.scores?.firstHitRank ?? null };
  }
  if (hit === false) {
    return { kind: "miss", rank: entry.scores?.firstHitRank ?? null };
  }
  return { kind: "notScored", rank: null };
}

const numericKeys = (rec: Record<string, unknown>): number[] =>
  Object.keys(rec)
    .map(Number)
    .filter((n) => Number.isInteger(n) && n > 0);

/** The k selector's options: the union of scored ks, ascending (spec A4). */
export function scoredKs(view: QuestionsView | undefined): number[] {
  const ks = new Set<number>();
  for (const q of view?.questions ?? []) {
    for (const k of q.scores ? numericKeys(q.scores.hit) : []) {
      ks.add(k);
    }
  }
  return [...ks].sort((a, b) => a - b);
}

/** Keep the preferred k when this run scored it; else 5; else the largest scored k (spec D2). */
export function defaultK(ks: number[], preferred: number | null): number | null {
  if (preferred !== null && ks.includes(preferred)) {
    return preferred;
  }
  if (ks.includes(DEFAULT_HIT_K)) {
    return DEFAULT_HIT_K;
  }
  return ks.length > 0 ? (ks[ks.length - 1] ?? null) : null;
}

export interface QuestionRowModel {
  id: string;
  icon: OutcomeKind;
  word: string;
  /** The question, or a dash when the golden set isn't on disk. */
  text: string;
  accessibleName: string;
}

function rowWords(o: Outcome, k: number | null): { word: string; spoken: string } {
  switch (o.kind) {
    case "error":
      return { word: "error", spoken: "query failed" };
    case "excluded":
      return { word: "excluded", spoken: "excluded" };
    case "hit":
      return o.rank === null ? { word: "hit", spoken: "hit" } : { word: `rank ${o.rank}`, spoken: `hit at rank ${o.rank}` };
    case "miss":
      return { word: "miss", spoken: `miss at k ${k ?? DASH}` };
    case "notScored":
      return { word: "not scored", spoken: "not scored" };
  }
}

export function toQuestionRow(entry: QuestionEntry, k: number | null, goldenAvailable: boolean): QuestionRowModel {
  const o = outcome(entry, k);
  const { word, spoken } = rowWords(o, k);
  const text = goldenAvailable ? entry.question : null;
  return {
    id: entry.id,
    icon: o.kind,
    word,
    text: text ?? DASH,
    accessibleName: [entry.id, text, spoken].filter((p): p is string => p !== null && p !== "").join(", "),
  };
}

export interface DrawerNote {
  tone: "error" | "plain" | "muted";
  text: string;
}

export interface ChunkGroup {
  label: string;
  beyond: boolean;
  chunks: RetrievedContext[];
}

export interface DrawerModel {
  outcome: { kind: OutcomeKind; text: string };
  /** Null when the golden set isn't on disk or the server sent no text. */
  question: string | null;
  meta: string | null;
  coverage: { k: string; value: string }[] | null;
  notes: DrawerNote[];
  groups: ChunkGroup[];
}

function headerText(entry: QuestionEntry, o: Outcome, k: number | null): string {
  switch (o.kind) {
    case "error":
      return "Query failed";
    case "excluded":
      return "Excluded";
    case "hit":
      return o.rank === null ? "Hit" : `Hit at rank ${o.rank}`;
    case "miss": {
      if (o.rank !== null) {
        return `Miss at k = ${k ?? DASH} (first hit at rank ${o.rank})`;
      }
      const ks = entry.scores ? numericKeys(entry.scores.hit) : [];
      return `No hit in top ${ks.length > 0 ? Math.max(...ks) : (k ?? DASH)}`;
    }
    case "notScored":
      return "Not scored";
  }
}

const byRank = (a: RetrievedContext, b: RetrievedContext) => (a.rank ?? Infinity) - (b.rank ?? Infinity);

function chunkGroups(contexts: RetrievedContext[], k: number | null): ChunkGroup[] {
  const sorted = [...contexts].sort(byRank);
  if (k === null) {
    // No scored k (stale or unscored run): one group, no split (not in the design).
    return sorted.length > 0 ? [{ label: "Retrieved chunks", beyond: false, chunks: sorted }] : [];
  }
  const within = sorted.filter((c) => c.rank !== null && c.rank <= k);
  const beyond = sorted.filter((c) => c.rank === null || c.rank > k);
  return [
    { label: `Within k = ${k}`, beyond: false, chunks: within },
    { label: `Beyond k = ${k}`, beyond: true, chunks: beyond },
  ].filter((g) => g.chunks.length > 0);
}

export function toDrawer(
  entry: QuestionEntry,
  k: number | null,
  opts: { goldenAvailable: boolean; goldenVersion: string | null },
): DrawerModel {
  const o = outcome(entry, k);
  const metaParts = [entry.type, entry.latencyMs === null ? null : `${Math.round(entry.latencyMs)} ms`].filter(
    (p): p is string => p !== null && p !== "",
  );
  const notes: DrawerNote[] = [];
  if (!opts.goldenAvailable) {
    const version = opts.goldenVersion ? `golden set ${shortId(opts.goldenVersion)}` : "golden set";
    notes.push({ tone: "muted", text: `Question text unavailable (${version} not on disk).` });
  }

  const model: DrawerModel = {
    outcome: { kind: o.kind, text: headerText(entry, o, k) },
    question: opts.goldenAvailable ? entry.question : null,
    meta: metaParts.length > 0 ? metaParts.join(" · ") : null,
    coverage: null,
    notes,
    groups: [],
  };

  if (o.kind === "error") {
    notes.push({ tone: "error", text: entry.error ?? "" }, { tone: "plain", text: "This query failed, so nothing was retrieved." });
    return model;
  }
  if (o.kind === "excluded") {
    notes.push({ tone: "plain", text: "Unanswerable question: excluded from Recall, MRR and coverage. Shown for inspection only." });
  }
  const scores = entry.scores;
  if (scores) {
    model.coverage = numericKeys(scores.coverage)
      .sort((a, b) => a - b)
      .map((n) => ({ k: String(n), value: fixed(scores.coverage[String(n)], 2) }));
  }
  const contexts = entry.contexts ?? [];
  if (contexts.length === 0) {
    notes.push({ tone: "muted", text: "No chunks were returned." });
  }
  model.groups = chunkGroups(contexts, k);
  return model;
}

/** Long titles keep both ends: "kubernetes-con…-pods.md" (spec A8). */
export function middleTruncate(title: string, max: number): string {
  if (title.length <= max) {
    return title;
  }
  const keep = max - 1;
  const head = Math.ceil(keep / 2);
  return `${title.slice(0, head)}…${title.slice(title.length - (keep - head))}`;
}
