import type { CompareView, FlipEntry, Mcnemar, MetricPair, RecipesView, RunListItem } from "../../api/evalTypes";
import { DASH, metric3, ms, seconds1 } from "../../lib/format";
import { shortId } from "../../lib/shortId";
import { formatRelative } from "../../lib/time";
import { DEFAULT_HIT_K } from "../../limits";

// S4 Compare rules (design §6.1, §6.2; eval-ui-compare A3–A10, PD3, PD13). Pure, so they are
// tested without the DOM; components render this module's output only.

export type Side = "a" | "b";

export interface Pair {
  a: number;
  b: number;
}

const PAIR = /^(\d+),(\d+)$/;

/** `compare=7,8` → {a: 7, b: 8}; anything else is null, meaning "use defaults" (spec A3). */
export function parsePair(param: string | null): Pair | null {
  const m = param === null ? null : PAIR.exec(param);
  if (!m) {
    return null;
  }
  const a = Number(m[1]);
  const b = Number(m[2]);
  return Number.isSafeInteger(a) && Number.isSafeInteger(b) ? { a, b } : null;
}

export function pairString(p: Pair): string {
  return `${p.a},${p.b}`;
}

// ---- Panel text and refetch signature (A6, D3) ----

/** S1's latestCompleteRun ids; a change refetches the picker runs (spec D3, PD9). */
export function signatureOf(recipes: RecipesView | undefined): string {
  return recipes?.recipes.map((r) => `${r.name}:${r.latestCompleteRun?.id ?? ""}`).join("|") ?? "";
}

/** Golden, corpus, k and n; a null part is left out (spec A6). */
export function identityLine(v: CompareView): string {
  return [
    v.goldenVersion === null ? null : `Golden ${shortId(v.goldenVersion)}`,
    v.corpusHash === null ? null : `corpus ${shortId(v.corpusHash)}`,
    v.k === null ? null : `k ${v.k}`,
    v.nQuestions === null ? null : `${v.nQuestions} scored questions`,
  ]
    .filter((p): p is string => p !== null)
    .join(" · ");
}

// ---- Pickers (A4, A5, PD3) ----

export interface PickerOption {
  id: number;
  label: string;
  /** On the current golden version (or the current version is unknown). */
  current: boolean;
}

export interface PickerGroup {
  recipe: string;
  options: PickerOption[];
}

function optionLabel(r: RunListItem & { id: number }, old: boolean, now: number): string {
  const finished = r.finishedAt === null ? Number.NaN : Date.parse(r.finishedAt);
  let label = `${r.recipe} · run #${r.id}`;
  if (Number.isFinite(finished)) {
    label += ` · ${formatRelative(now - finished)}`;
  }
  if (old) {
    label += ` (golden ${r.goldenVersion ? shortId(r.goldenVersion) : DASH}, old)`;
  }
  // COMPLETE with no headline metrics: scores aren't current, so the server answers 409 (spec A4).
  if (r.headlineMetrics === null) {
    label += " · scores stale";
  }
  return label;
}

/**
 * One group per recipe with a COMPLETE run, in /recipes order, then recipes /recipes doesn't list,
 * by name. Within a group: current-golden runs newest first, then old ones newest first.
 */
export function pickerGroups(
  runs: RunListItem[],
  recipeOrder: string[],
  currentGoldenVersion: string | null,
  now: number,
): PickerGroup[] {
  const byRecipe = new Map<string, PickerOption[]>();
  for (const r of runs) {
    if (r.status !== "COMPLETE" || r.id === null) {
      continue;
    }
    const old = currentGoldenVersion !== null && r.goldenVersion !== currentGoldenVersion;
    const options = byRecipe.get(r.recipe) ?? [];
    options.push({ id: r.id, label: optionLabel({ ...r, id: r.id }, old, now), current: !old });
    byRecipe.set(r.recipe, options);
  }
  const rank = (name: string) => {
    const i = recipeOrder.indexOf(name);
    return i < 0 ? recipeOrder.length : i;
  };
  return [...byRecipe.entries()]
    .sort(([x], [y]) => rank(x) - rank(y) || (x < y ? -1 : x > y ? 1 : 0))
    .map(([recipe, options]) => ({
      recipe,
      options: options.sort((x, y) => Number(y.current) - Number(x.current) || y.id - x.id),
    }));
}

/** A = newest of the first group; B = newest of the next group, else the second newest of A's. */
function pairFrom(idsPerGroup: number[][]): Pair | null {
  const first = idsPerGroup.findIndex((ids) => ids.length > 0);
  const a = idsPerGroup[first]?.[0];
  if (a === undefined) {
    return null;
  }
  const b = idsPerGroup.slice(first + 1).find((ids) => ids.length > 0)?.[0] ?? idsPerGroup[first]?.[1];
  return b === undefined ? null : { a, b };
}

/** Prefers current-golden runs so the default pair doesn't open on a 409 (spec A5). */
export function defaultPair(groups: PickerGroup[]): Pair | null {
  const current = groups.map((g) => g.options.filter((o) => o.current).map((o) => o.id));
  if (current.flat().length >= 2) {
    return pairFrom(current);
  }
  return pairFrom(groups.map((g) => g.options.map((o) => o.id).sort((x, y) => y - x)));
}

/**
 * A parsed side that is an option is kept; any other side takes its default. A fallback that
 * would equal the kept side takes the next candidate (PD3). Null with fewer than two runs.
 */
export function resolvePair(parsed: Pair | null, groups: PickerGroup[]): Pair | null {
  const def = defaultPair(groups);
  if (def === null) {
    return null;
  }
  const ids = groups.flatMap((g) => g.options.map((o) => o.id));
  const keepA = parsed !== null && ids.includes(parsed.a);
  const keepB = parsed !== null && ids.includes(parsed.b);
  if (parsed !== null && keepA && keepB) {
    return parsed;
  }
  if (parsed !== null && keepA) {
    return { a: parsed.a, b: [def.b, def.a, ...ids].find((id) => id !== parsed.a) ?? def.b };
  }
  if (parsed !== null && keepB) {
    return { a: [def.a, def.b, ...ids].find((id) => id !== parsed.b) ?? def.a, b: parsed.b };
  }
  return def;
}

// ---- Deltas (A7) ----

export type DeltaKind = "rate" | "ms" | "s";

export function formatRate(v: number | null): string {
  return metric3(v);
}

export function formatMs(v: number | null): string {
  return ms(v);
}

export function formatIndexSeconds(v: number | null): string {
  return seconds1(v);
}

const MINUS = "\u2212";
const ABS_FORMAT: Record<DeltaKind, (v: number) => string> = { rate: metric3, ms, s: seconds1 };

/** Always signed: +, U+2212 −, and no sign when it rounds to zero (spec A7). */
export function formatDelta(v: number | null, kind: DeltaKind): string {
  if (v === null || !Number.isFinite(v)) {
    return DASH;
  }
  const abs = ABS_FORMAT[kind](Math.abs(v));
  if (!/[1-9]/.test(abs)) {
    return abs;
  }
  return `${v < 0 ? MINUS : "+"}${abs}`;
}

export interface DeltaRow {
  key: string;
  label: string;
  a: string;
  b: string;
  delta: string;
}

const numericKeys = (rec: Record<string, unknown>): number[] =>
  Object.keys(rec)
    .map(Number)
    .filter((n) => Number.isInteger(n) && n > 0)
    .sort((x, y) => x - y);

function coverageK(view: CompareView): number | null {
  const ks = numericKeys(view.metrics.meanCoverageAt);
  return ks.includes(DEFAULT_HIT_K) ? DEFAULT_HIT_K : (ks[ks.length - 1] ?? null);
}

/** Table rows and one footnote per null kind and run (spec A7). */
export function deltaRows(view: CompareView): { rows: DeltaRow[]; footnotes: string[] } {
  const m = view.metrics;
  const specs: { key: string; label: string; pair: MetricPair | undefined; kind: DeltaKind }[] = [
    ...numericKeys(m.recallAt).map((k) => ({ key: `recall-${k}`, label: `Recall@${k}`, pair: m.recallAt[String(k)], kind: "rate" as const })),
    { key: "mrr", label: "MRR", pair: m.mrr, kind: "rate" },
  ];
  const ck = coverageK(view);
  if (ck !== null) {
    specs.push({ key: "coverage", label: `Coverage@${ck}`, pair: m.meanCoverageAt[String(ck)], kind: "rate" });
  }
  specs.push(
    { key: "p50", label: "Latency p50", pair: m.latencyP50Ms, kind: "ms" },
    { key: "p95", label: "Latency p95", pair: m.latencyP95Ms, kind: "ms" },
    { key: "tti", label: "Time to index", pair: m.timeToIndexS, kind: "s" },
  );

  const cell: Record<DeltaKind, (v: number | null) => string> = { rate: formatRate, ms: formatMs, s: formatIndexSeconds };
  const footnotes: string[] = [];
  const note = (text: string) => {
    if (!footnotes.includes(text)) {
      footnotes.push(text);
    }
  };
  const rows = specs.map(({ key, label, pair, kind }) => {
    const a = pair?.a ?? null;
    const b = pair?.b ?? null;
    for (const [v, id] of [
      [a, view.a.id],
      [b, view.b.id],
    ] as const) {
      if (v === null) {
        note(
          key === "tti"
            ? `— not available: run #${id ?? DASH} was already indexed, so it has no time to index.`
            : `— not available for run #${id ?? DASH}.`,
        );
      }
    }
    const delta = a === null || b === null ? null : (pair?.delta ?? null);
    return { key, label, a: cell[kind](a), b: cell[kind](b), delta: formatDelta(delta, kind) };
  });
  return { rows, footnotes };
}

// ---- McNemar (A8) ----

const SIGNIFICANT = 0.05;
const P_FLOOR = 0.001;

export function mcnemarLines(m: Mcnemar | null, absentReason: string | null): { stats: string | null; sentence: string } {
  if (m === null) {
    return { stats: null, sentence: absentReason ?? DASH };
  }
  const k = m.k ?? DEFAULT_HIT_K;
  const p = m.pValue;
  const pText = p === null ? `p = ${DASH}` : p < P_FLOOR ? `p < ${P_FLOOR}` : `p = ${p.toFixed(3)}`;
  const n = (v: number | null) => (v === null ? DASH : String(v));
  const stats = `${pText}   n = ${n(m.nQuestions)}   discordant ${n(m.discordant)} (A only ${n(m.aOnly)}, B only ${n(m.bOnly)})`;
  const sentence =
    p !== null && p < SIGNIFICANT
      ? `A and B differ at Recall@${k} (p < ${SIGNIFICANT}): B hits ${n(m.bOnly)} questions A misses; A hits ${n(m.aOnly)} that B misses.`
      : `No significant difference at Recall@${k}.`;
  return { stats, sentence };
}

// ---- Flips (A9) ----

export function flipKs(view: CompareView): number[] {
  return numericKeys(view.flips);
}

export interface FlipRow {
  id: string;
  text: string;
  rank: string;
  accessibleName: string;
}

function flipRow(e: FlipEntry, side: Side): FlipRow {
  const rank = side === "a" ? e.aFirstHitRank : e.bFirstHitRank;
  const hit = rank === null ? `hit by ${side.toUpperCase()}` : `hit by ${side.toUpperCase()} at rank ${rank}`;
  return {
    id: e.id,
    text: e.question ?? DASH,
    rank: rank === null ? DASH : `rank ${rank}`,
    accessibleName: [e.id, e.question, hit].filter((p): p is string => p !== null && p !== "").join(", "),
  };
}

export function flipRows(view: CompareView, k: number): { a: FlipRow[]; b: FlipRow[]; aCount: number; bCount: number } {
  const f = view.flips[String(k)];
  if (!f) {
    return { a: [], b: [], aCount: 0, bCount: 0 };
  }
  return { a: f.aOnly.map((e) => flipRow(e, "a")), b: f.bOnly.map((e) => flipRow(e, "b")), aCount: f.aOnlyCount, bCount: f.bOnlyCount };
}

// ---- 404 (A10) ----

const NOT_FOUND = /^run (\d+) not found$/;

/** The side(s) whose run is gone; both when the detail can't be read or names neither run. */
export function goneRunId(detail: string, a: number, b: number): Side[] {
  const m = NOT_FOUND.exec(detail);
  const id = m ? Number(m[1]) : Number.NaN;
  const sides: Side[] = [];
  if (id === a) {
    sides.push("a");
  }
  if (id === b) {
    sides.push("b");
  }
  return sides.length > 0 ? sides : ["a", "b"];
}
