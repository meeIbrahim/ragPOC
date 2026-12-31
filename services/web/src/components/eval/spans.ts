// Matched evidence spans in a chunk (eval-ui-questions A8). The server sends [start, end) offsets
// into the chunk text; they are untrusted, so sort, clamp, drop empty or reversed ranges and merge
// overlaps before cutting. The segments always join back to the input text. Offsets count code
// points (analytics slices a Python str), so they are mapped to UTF-16 indices for String.slice.

export interface Segment {
  text: string;
  matched: boolean;
}

/** UTF-16 index of each code point index (length = code points + 1); null when they are the same. */
function codeUnitIndex(text: string): number[] | null {
  if (!/[\uD800-\uDFFF]/.test(text)) {
    return null;
  }
  const index = [0];
  for (const ch of text) {
    index.push((index[index.length - 1] ?? 0) + ch.length);
  }
  return index;
}

export function splitSpans(text: string, spans: readonly (readonly [number, number])[] | null | undefined): Segment[] {
  const units = codeUnitIndex(text);
  const points = units ? units.length - 1 : text.length;
  const clamp = (v: number) => {
    if (!Number.isFinite(v)) {
      return NaN;
    }
    const cp = Math.max(0, Math.min(points, Math.trunc(v)));
    return units ? (units[cp] ?? text.length) : cp;
  };
  const ranges = (spans ?? [])
    .map(([s, e]) => [clamp(s), clamp(e)] as const)
    .filter(([s, e]) => !Number.isNaN(s) && !Number.isNaN(e) && e > s)
    .sort((a, b) => a[0] - b[0]);

  const merged: [number, number][] = [];
  for (const [s, e] of ranges) {
    const last = merged[merged.length - 1];
    if (last && s <= last[1]) {
      last[1] = Math.max(last[1], e);
    } else {
      merged.push([s, e]);
    }
  }
  if (merged.length === 0) {
    return [{ text, matched: false }];
  }

  const out: Segment[] = [];
  let at = 0;
  for (const [s, e] of merged) {
    if (s > at) {
      out.push({ text: text.slice(at, s), matched: false });
    }
    out.push({ text: text.slice(s, e), matched: true });
    at = e;
  }
  if (at < text.length) {
    out.push({ text: text.slice(at), matched: false });
  }
  return out;
}
