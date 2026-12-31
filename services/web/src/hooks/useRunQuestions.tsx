import { createContext, useCallback, useContext, useEffect, useRef, useState, type ReactNode } from "react";
import { getQuestions, toEvalError, type EvalError } from "../api/eval";
import type { MetricsStatus, QuestionsView } from "../api/evalTypes";

// Per-run questions cache (design §4.4 "cached per run id"; eval-ui-questions A2, D1, PD3). S2's
// list, its drawer and later S4 read the same entry, so one run is fetched once per page life.

interface Store {
  cache: Map<number, QuestionsView>;
  inflight: Map<number, Promise<QuestionsView>>;
}

const createStore = (): Store => ({ cache: new Map(), inflight: new Map() });

/**
 * One shared request per run id. No abort signal: several consumers wait on the same promise, and
 * a result that lands after its consumer left still fills the cache for the next one.
 */
function load(store: Store, id: number, force: boolean): Promise<QuestionsView> {
  // A forced (rescore) refetch never reuses a pending request: it may predate the rescore.
  const pending = force ? undefined : store.inflight.get(id);
  if (pending) {
    return pending;
  }
  const cached = force ? undefined : store.cache.get(id);
  if (cached) {
    return Promise.resolve(cached);
  }
  const request: Promise<QuestionsView> = getQuestions(id)
    .then((view) => {
      // A request replaced by a forced refetch doesn't overwrite the newer result.
      if (store.inflight.get(id) === request) {
        store.cache.set(id, view);
      }
      return view;
    })
    .finally(() => {
      if (store.inflight.get(id) === request) {
        store.inflight.delete(id);
      }
    });
  store.inflight.set(id, request);
  return request;
}

const StoreContext = createContext<Store | null>(null);

export function QuestionsCacheProvider({ children }: { children: ReactNode }) {
  const [store] = useState(createStore);
  return <StoreContext.Provider value={store}>{children}</StoreContext.Provider>;
}

export interface RunQuestions {
  data: QuestionsView | undefined;
  error: EvalError | undefined;
  loading: boolean;
  refresh: () => void;
}

interface Options {
  enabled: boolean;
  /** The Evaluation tab is selected. */
  active: boolean;
  /** The shown run's metrics status; a cached payload with another status is refetched once. */
  metricsStatus?: MetricsStatus;
}

interface Local {
  runId: number | null;
  data?: QuestionsView;
  error?: EvalError;
}

export function useRunQuestions(runId: number | null, { enabled, active, metricsStatus }: Options): RunQuestions {
  const shared = useContext(StoreContext);
  // Outside a provider (a drawer rendered alone) each hook keeps its own store.
  const [own] = useState(createStore);
  const store = shared ?? own;
  const [local, setLocal] = useState<Local>({ runId: null });
  const [nonce, setNonce] = useState(0);
  // The last `runId:status` refetched for a status mismatch, so a payload still stale doesn't loop.
  const refetchedFor = useRef<string | null>(null);

  const mine = local.runId === runId ? local : undefined;
  // The shared cache wins over this hook's own copy, so a refresh by another consumer shows here too.
  const data = runId === null ? undefined : (store.cache.get(runId) ?? mine?.data);
  const error = mine?.error;
  const wanted = enabled && active && runId !== null;

  // data's status is a dependency, so a first payload that comes back with another status refetches once.
  useEffect(() => {
    if (!wanted || runId === null) {
      return;
    }
    const cached = store.cache.get(runId);
    const mismatch = cached !== undefined && metricsStatus !== undefined && cached.metricsStatus !== metricsStatus;
    const key = `${runId}:${metricsStatus}`;
    if (cached && !(mismatch && refetchedFor.current !== key)) {
      return;
    }
    if (mismatch) {
      refetchedFor.current = key;
    }
    let live = true;
    load(store, runId, mismatch).then(
      (view) => live && setLocal({ runId, data: view }),
      (e: unknown) => live && setLocal({ runId, error: toEvalError(e) }),
    );
    return () => {
      live = false;
    };
  }, [wanted, runId, metricsStatus, store, nonce, data?.metricsStatus]);

  const refresh = useCallback(() => {
    if (runId === null) {
      return;
    }
    store.cache.delete(runId);
    setLocal({ runId });
    setNonce((n) => n + 1);
  }, [runId, store]);

  return { data, error, loading: wanted && data === undefined && error === undefined, refresh };
}
