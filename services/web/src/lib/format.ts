// Number text for the eval screens (eval-ui-run-control PD13). Missing values read as a dash.

export const DASH = "—";

const finite = (v: number | null | undefined): v is number => typeof v === "number" && Number.isFinite(v);

/** Metric values (recall, MRR, coverage): 3 decimals. */
export function metric3(v: number | null | undefined): string {
  return finite(v) ? v.toFixed(3) : DASH;
}

/** Latencies: whole milliseconds. */
export function ms(v: number | null | undefined): string {
  return finite(v) ? `${Math.round(v)} ms` : DASH;
}

/** Durations in seconds (time to index): one decimal. */
export function seconds1(v: number | null | undefined): string {
  return finite(v) ? `${v.toFixed(1)} s` : DASH;
}
