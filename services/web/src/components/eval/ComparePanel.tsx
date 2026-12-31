import { useCallback, useEffect, useId, useMemo, useRef, useState } from "react";
import type { CompareView, RecipesView } from "../../api/evalTypes";
import { useCompare } from "../../hooks/useCompare";
import { useCompareRuns } from "../../hooks/useCompareRuns";
import { useCompareSelection } from "../../hooks/useCompareSelection";
import { useNow } from "../../hooks/useNow";
import { refreshReason } from "../../lib/evalErrors";
import { shortId } from "../../lib/shortId";
import { useUrlParam } from "../../lib/urlState";
import { EVAL_NOW_TICK_MS } from "../../limits";
import { Button } from "../ui/Button";
import { InfoIcon } from "../ui/icons";
import { InlineError } from "../ui/InlineError";
import { RefreshStatus } from "../ui/RefreshStatus";
import { ServiceUnavailable } from "../ui/ServiceUnavailable";
import {
  deltaRows,
  flipKs,
  flipRows,
  goneRunId,
  pairString,
  parsePair,
  pickerGroups,
  resolvePair,
  type Pair,
  type Side,
} from "./compareModel";
import { DeltaTable } from "./DeltaTable";
import { FlipList } from "./FlipList";
import { McNemarCard } from "./McNemarCard";
import { QuestionDrawer } from "./QuestionDrawer";
import { defaultK } from "./questionModel";
import { RunPicker } from "./RunPicker";
import panel from "./EvalView.module.css";
import styles from "./ComparePanel.module.css";

interface Props {
  /** The Evaluation tab is selected: gates requests and URL writes (spec A13). */
  active: boolean;
  /** S1's polled data: recipe order, current golden version and the D3 refetch signature. */
  recipes: RecipesView | undefined;
  /** The page-level k shared with S2's "hit @" (eval-ui-questions D2, spec A9). */
  preferredK: number | null;
  onK: (k: number) => void;
}

/** S1's latestCompleteRun ids; a change refetches the picker runs (spec D3, PD9). */
function signatureOf(recipes: RecipesView | undefined): string {
  return recipes?.recipes.map((r) => `${r.name}:${r.latestCompleteRun?.id ?? ""}`).join("|") ?? "";
}

function identityLine(v: CompareView): string {
  return [
    v.goldenVersion === null ? null : `Golden ${shortId(v.goldenVersion)}`,
    v.corpusHash === null ? null : `corpus ${shortId(v.corpusHash)}`,
    v.k === null ? null : `k ${v.k}`,
    v.nQuestions === null ? null : `${v.nQuestions} scored questions`,
  ]
    .filter((p): p is string => p !== null)
    .join(" · ");
}

/**
 * S4 (design §6; eval-ui-compare). The pair comes from `compare=a,b`, resolved against the
 * COMPLETE runs (PD3); a run gone with a 404 is excluded so its side falls back (PD4). A flip row
 * opens the S3 drawer on the run that hit it, with `q` in the URL (D1, A12, PD7).
 */
export function ComparePanel({ active, recipes, preferredK, onK }: Props) {
  const titleId = useId();
  const runs = useCompareRuns(active, signatureOf(recipes));
  const now = useNow(EVAL_NOW_TICK_MS, active);
  const [gone, setGone] = useState<ReadonlySet<number>>(() => new Set());
  const [goneNote, setGoneNote] = useState<string | null>(null);

  const order = useMemo(() => recipes?.recipes.map((r) => r.name) ?? [], [recipes]);
  const currentGolden = recipes?.currentGoldenVersion ?? null;
  const groups = useMemo(
    () => runs.data && pickerGroups(runs.data.filter((r) => r.id === null || !gone.has(r.id)), order, currentGolden, now),
    [runs.data, gone, order, currentGolden, now],
  );
  const param = useUrlParam("compare");
  const parsed = parsePair(param);
  const pair = groups ? resolvePair(parsed, groups) : null;
  const pairKey = pair ? pairString(pair) : null;
  const compare = useCompare(pair, active);
  const data = compare.data;

  const ks = data ? flipKs(data) : [];
  const k = defaultK(ks, preferredK);
  const flips = data && k !== null ? flipRows(data, k) : undefined;
  let flipIds: { a: string[]; b: string[] } | undefined;
  if (flips) {
    flipIds = { a: flips.a.map((r) => r.id), b: flips.b.map((r) => r.id) };
  } else if (compare.error || (data && k === null)) {
    // No flips will come for this pair, so a q in the URL can't be one.
    flipIds = { a: [], b: [] };
  }
  const selection = useCompareSelection({ flipIds, active });
  const { setPair, closeQuestion } = selection;

  // The resolved pair goes back to the URL by replace, once runs are in (spec A3, A5, PD3).
  useEffect(() => {
    const resolved = parsePair(pairKey);
    // No compare param means S4 was just closed; EvalView unmounts this panel.
    if (active && param !== null && resolved !== null && pairKey !== param) {
      setPair(resolved);
    }
  }, [active, pairKey, param, setPair]);

  // A 404: the gone run(s) drop out of the options, the runs list is refetched (spec A10, PD4).
  const handled = useRef<unknown>(null);
  const { refresh: refreshRuns } = runs;
  useEffect(() => {
    const error = compare.error;
    if (error?.kind !== "notFound" || pair === null || handled.current === error) {
      return;
    }
    handled.current = error;
    const ids = [...new Set(goneRunId(error.message, pair.a, pair.b).map((s) => pair[s]))];
    setGone((g) => new Set([...g, ...ids]));
    setGoneNote(ids.length === 1 ? `Run #${ids[0]} no longer exists.` : `Runs #${pair.a} and #${pair.b} no longer exist.`);
    refreshRuns();
  }, [compare.error, pair, refreshRuns]);

  const choose = (side: Side, id: number) => {
    if (pair) {
      setGoneNote(null);
      setPair({ ...pair, [side]: id });
    }
  };

  // Focus goes back to the flip row when the drawer closes (spec A12, questions PD9).
  const [focusRequest, setFocusRequest] = useState<{ side: Side; id: string; n: number } | null>(null);
  const side = selection.side;
  const closeDrawer = useCallback(
    (id: string) => {
      closeQuestion();
      if (side) {
        setFocusRequest((r) => ({ side, id, n: (r?.n ?? 0) + 1 }));
      }
    },
    [closeQuestion, side],
  );

  const drawerRun = data && side ? (side === "a" ? data.a.id : data.b.id) : null;
  const drawerIds = flips && side ? flips[side].map((r) => r.id) : undefined;

  return (
    <>
      <div className={styles.scroll}>
        <div className={styles.header}>
          <div className={styles.titleRow}>
            <h2 id={titleId} className={panel.heading}>
              Compare runs
            </h2>
            <Button variant="ghost" aria-label="Close compare" onClick={selection.close}>
              Close
            </Button>
          </div>
          {runs.data && runs.error && <RefreshStatus reason={refreshReason(runs.error)} />}
        </div>
        {body()}
      </div>
      {drawerRun !== null && selection.q !== null && drawerIds !== undefined && (
        <QuestionDrawer
          runId={drawerRun}
          questionId={selection.q}
          questionIds={drawerIds}
          k={k}
          goldenVersion={data?.goldenVersion ?? null}
          active={active}
          onNavigate={selection.openQuestion}
          onClose={closeDrawer}
        />
      )}
    </>
  );

  // Render functions, not nested components: a nested component would remount every render.
  function body() {
    if (!groups) {
      if (runs.error?.kind === "unavailable") {
        return <ServiceUnavailable onRetry={runs.refresh} retrying={runs.loading} />;
      }
      if (runs.error) {
        return <Retry message="Couldn't load runs." onRetry={runs.refresh} busy={runs.loading} />;
      }
      return (
        <>
          {pickers(null, true)}
          <DeltaTable rows={null} footnotes={[]} />
        </>
      );
    }
    if (pair === null) {
      return <p className={styles.empty}>Comparing needs two completed runs. Run an evaluation on each recipe first.</p>;
    }
    return (
      <>
        {pickers(pair, false)}
        {goneNote !== null && <p className={styles.note}>{goneNote}</p>}
        {result(pair)}
      </>
    );
  }

  function pickers(p: Pair | null, disabled: boolean) {
    return (
      <div className={styles.pickers}>
        <RunPicker label="A" id={`${titleId}-a`} groups={groups ?? []} value={p?.a ?? null} disabled={disabled} onChange={(id) => choose("a", id)} />
        <RunPicker label="B" id={`${titleId}-b`} groups={groups ?? []} value={p?.b ?? null} disabled={disabled} onChange={(id) => choose("b", id)} />
      </div>
    );
  }

  function result(p: Pair) {
    const error = compare.error;
    if (error?.kind === "unavailable") {
      return <ServiceUnavailable onRetry={compare.refresh} retrying={compare.loading} />;
    }
    if (error?.kind === "conflict") {
      return (
        <div className={styles.refused}>
          <p className={styles.refusedTitle}>
            <InfoIcon />
            <span>These runs can't be compared</span>
          </p>
          <p className={styles.detail}>{error.message}</p>
          <p className={styles.hint}>Pick two completed runs scored on the same golden set, corpus and k.</p>
        </div>
      );
    }
    // A 404 is resolved by the effect above on the next render; the skeleton bridges it.
    if (error && error.kind !== "notFound") {
      return <Retry message={`Couldn't compare runs #${p.a} and #${p.b}.`} onRetry={compare.refresh} busy={compare.loading} />;
    }
    if (!data) {
      return <DeltaTable rows={null} footnotes={[]} />;
    }
    const { rows, footnotes } = deltaRows(data);
    return (
      <>
        <div className={styles.identity}>
          <p className={styles.meta}>{identityLine(data)}</p>
          {data.sameFingerprint && (
            <p className={styles.info}>
              <InfoIcon />
              <span>Both runs used the same index fingerprint, so differences come from run-to-run variation.</span>
            </p>
          )}
        </div>
        <DeltaTable rows={rows} footnotes={footnotes} />
        <McNemarCard mcnemar={data.mcnemar} absentReason={data.mcnemarAbsentReason} />
        {flipSection()}
      </>
    );
  }

  function flipSection() {
    if (!flips || k === null) {
      return null;
    }
    const none = flips.a.length === 0 && flips.b.length === 0;
    const column = (s: Side) => {
      const label = s === "a" ? "A only" : "B only";
      const rows = flips[s];
      const count = s === "a" ? flips.aCount : flips.bCount;
      return (
        <div className={styles.column}>
          <h3 className={styles.columnTitle}>
            {label} ({count})
          </h3>
          <FlipList
            idPrefix={`flip-${s}`}
            label={label}
            rows={rows}
            emptyText={`None at k = ${k}.`}
            openId={side === s ? selection.q : null}
            onOpen={selection.openQuestion}
            onEscape={selection.closeQuestion}
            focusRequest={focusRequest?.side === s ? focusRequest : null}
          />
        </div>
      );
    };
    return (
      <section className={styles.flips} aria-label="Flips">
        <label className={styles.kLabel}>
          Flips at k
          <select className={styles.kSelect} value={k} onChange={(e) => onK(Number(e.target.value))}>
            {ks.map((n) => (
              <option key={n} value={n}>
                {n}
              </option>
            ))}
          </select>
        </label>
        {none ? (
          <p className={styles.empty}>No flips at k = {k}: both runs hit the same questions.</p>
        ) : (
          <div className={styles.columns}>
            {column("a")}
            {column("b")}
          </div>
        )}
      </section>
    );
  }
}

function Retry({ message, onRetry, busy }: { message: string; onRetry: () => void; busy: boolean }) {
  return (
    <div className={styles.error}>
      <InlineError>{message}</InlineError>
      <Button variant="secondary" busy={busy} onClick={onRetry}>
        Try again
      </Button>
    </div>
  );
}
