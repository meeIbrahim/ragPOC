// Matched evidence spans in a chunk (eval-ui-questions A8). The server sends [start, end) offsets
// into the chunk text; they are untrusted, so sort, clamp, drop empty or reversed ranges and merge
// overlaps before cutting. The segments always join back to the input text.

export interface Segment {
  text: string;
  matched: boolean;
}

export function splitSpans(text: string, spans: readonly (readonly [number, number])[] | null | undefined): Segment[] {
  const clamp = (v: number) => (Number.isFinite(v) ? Math.max(0, Math.min(text.length, Math.trunc(v))) : NaN);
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
