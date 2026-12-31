import {
  fromCompare,
  fromQuestions,
  fromRecipes,
  fromRunDetail,
  fromRunList,
  fromTrigger,
  type CompareView,
  type QuestionsView,
  type RecipesView,
  type RunDetail,
  type RunListItem,
  type TriggerResult,
  type WireCompare,
  type WireQuestions,
  type WireRecipes,
  type WireRunDetail,
  type WireRunList,
  type WireTrigger,
} from "./evalTypes";

// The analytics API through center's /eval/* proxy (eval-proxy). Kept apart from ApiError in
// http.ts (eval-ui-shell D3): these bodies are FastAPI's {"detail"} JSON, not Go's plain text.

/**
 * unavailable: 503 or 504 from center (analytics down or slow). notFound: 404. conflict: 409.
 * invalid: 400 or 422. server: any other non-2xx. network: no response, or a 2xx body that isn't
 * JSON. aborted: the caller cancelled.
 */
export type EvalErrorKind = "unavailable" | "notFound" | "conflict" | "invalid" | "server" | "network" | "aborted";

export class EvalError extends Error {
  readonly kind: EvalErrorKind;
  readonly status: number | undefined;

  constructor(kind: EvalErrorKind, message: string, status?: number) {
    super(message);
    this.name = "EvalError";
    this.kind = kind;
    this.status = status;
  }
}

const UNREACHABLE = "Couldn't reach the evaluation service.";

/** Any thrown value as an EvalError (a non-EvalError becomes kind "server"). */
export function toEvalError(e: unknown): EvalError {
  return e instanceof EvalError ? e : new EvalError("server", e instanceof Error ? e.message : String(e));
}

function kindFor(status: number): EvalErrorKind {
  switch (status) {
    case 503:
    case 504:
      return "unavailable";
    case 404:
      return "notFound";
    case 409:
      return "conflict";
    case 400:
    case 422:
      return "invalid";
    default:
      return "server";
  }
}

/** A string detail as is; a FastAPI 422 list as its msg values; anything else HTTP <status>. */
function messageFor(body: unknown, status: number): string {
  const detail = typeof body === "object" && body !== null ? (body as { detail?: unknown }).detail : undefined;
  if (typeof detail === "string" && detail !== "") {
    return detail;
  }
  if (Array.isArray(detail)) {
    const msgs = detail
      .map((item) => (typeof item === "object" && item !== null ? (item as { msg?: unknown }).msg : undefined))
      .filter((m): m is string => typeof m === "string" && m !== "");
    if (msgs.length > 0) {
      return msgs.join("; ");
    }
  }
  return `HTTP ${status}`;
}

async function readText(res: Response): Promise<string | undefined> {
  try {
    return await res.text();
  } catch {
    return undefined;
  }
}

function parse(text: string | undefined): { ok: true; value: unknown } | { ok: false } {
  if (text === undefined) {
    return { ok: false };
  }
  try {
    return { ok: true, value: JSON.parse(text) };
  } catch {
    return { ok: false };
  }
}

async function request(path: string, init: RequestInit, signal?: AbortSignal): Promise<unknown> {
  let res: Response;
  try {
    res = await fetch(path, signal ? { ...init, signal } : init);
  } catch (e) {
    // signal.aborted first: an abort with a custom reason rejects with that reason, not a DOMException.
    if (signal?.aborted || (e instanceof DOMException && e.name === "AbortError")) {
      throw new EvalError("aborted", "request aborted");
    }
    throw new EvalError("network", UNREACHABLE);
  }
  // The body is read once; a cut-off or non-JSON body never throws past here.
  const body = parse(await readText(res));
  if (signal?.aborted) {
    throw new EvalError("aborted", "request aborted");
  }
  if (!res.ok) {
    throw new EvalError(kindFor(res.status), messageFor(body.ok ? body.value : undefined, res.status), res.status);
  }
  if (!body.ok) {
    throw new EvalError("network", UNREACHABLE, res.status);
  }
  return body.value;
}

function get(path: string, signal?: AbortSignal): Promise<unknown> {
  return request(path, { method: "GET" }, signal);
}

function post(path: string, body: unknown, signal?: AbortSignal): Promise<unknown> {
  const init: RequestInit =
    body === undefined
      ? { method: "POST" }
      : { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) };
  return request(path, init, signal);
}

export async function getRecipes(signal?: AbortSignal): Promise<RecipesView> {
  return fromRecipes((await get("/eval/recipes", signal)) as WireRecipes);
}

/** No recipe: every recipe's runs (S4 pickers, eval-ui-compare). An empty string is still sent. */
export async function listRuns(recipe?: string, signal?: AbortSignal): Promise<RunListItem[]> {
  const path = recipe === undefined ? "/eval/runs" : `/eval/runs?${new URLSearchParams({ recipe })}`;
  return fromRunList((await get(path, signal)) as WireRunList);
}

export async function getRun(id: number, signal?: AbortSignal): Promise<RunDetail> {
  return fromRunDetail((await get(`/eval/runs/${id}`, signal)) as WireRunDetail);
}

export async function getQuestions(id: number, signal?: AbortSignal): Promise<QuestionsView> {
  return fromQuestions((await get(`/eval/runs/${id}/questions`, signal)) as WireQuestions);
}

export async function triggerRun(recipe: string, signal?: AbortSignal): Promise<TriggerResult> {
  return fromTrigger((await post("/eval/runs", { recipe }, signal)) as WireTrigger);
}

export async function cancelRun(id: number, signal?: AbortSignal): Promise<void> {
  await post(`/eval/runs/${id}/cancel`, undefined, signal);
}

export async function getCompare(a: number, b: number, signal?: AbortSignal): Promise<CompareView> {
  const q = new URLSearchParams({ a: String(a), b: String(b) });
  return fromCompare((await get(`/eval/compare?${q}`, signal)) as WireCompare);
}
