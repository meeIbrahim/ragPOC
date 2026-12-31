import { execFile } from "node:child_process";
import { promisify } from "node:util";
import type { APIRequestContext } from "@playwright/test";
import {
  type ContainerState,
  type RecipeLite,
  type RecipesProbe,
  aFinishedBeforeBMessage,
  classifyRun,
  formatElapsed,
  parseContainers,
  psArgs,
  restartFailedMessage,
  runFailedMessage,
  runTimeoutMessage,
  startArgs,
  stopArgs,
} from "./checks";

// Docker and API waits for the slice 1d acceptance (plan eval-ui-acceptance PD2, PD4, PD6, PD12).
// The spec waits on the API and asserts on the UI.

const run = promisify(execFile);

const envMs = (name: string, fallback: number) => {
  const v = Number(process.env[name]);
  return Number.isFinite(v) && v > 0 ? v : fallback;
};

export const RUN_TIMEOUT_MS = envMs("EVAL_RUN_TIMEOUT_MS", 15 * 60 * 1000);
export const RESTART_TIMEOUT_MS = envMs("EVAL_RESTART_TIMEOUT_MS", 60 * 1000);
const RUN_POLL_MS = 5000;
const LEFT_QUEUED_POLL_MS = 200;
const LEFT_QUEUED_CAP_MS = 10_000;
const RESTART_POLL_MS = 2000;
// A preflight request against a dead port fails at once; this caps a hung center (spec V5: 30 s).
const PREFLIGHT_REQUEST_MS = 10_000;
// Enough of an error body to name the cause without dumping an HTML page into the message.
const PROBE_ERROR_MAX_CHARS = 200;

const sleep = (ms: number) => new Promise((r) => setTimeout(r, ms));

export interface RunState {
  id: number;
  status: string;
  failure_reason: string | null;
}

export function logStep(label: string, startedAt: number): void {
  console.log(`[slice-1d] ${label} after ${formatElapsed(Date.now() - startedAt)}`);
}

export async function probeRecipes(request: APIRequestContext): Promise<RecipesProbe> {
  try {
    const res = await request.get("/eval/recipes", { timeout: PREFLIGHT_REQUEST_MS, failOnStatusCode: false });
    if (res.status() !== 200) {
      return { ok: false, status: res.status(), error: (await res.text()).slice(0, PROBE_ERROR_MAX_CHARS) };
    }
    const body = (await res.json()) as { recipes: RecipeLite[] };
    return { ok: true, recipes: body.recipes };
  } catch (e) {
    return { ok: false, error: e instanceof Error ? e.message.split("\n")[0] ?? e.message : String(e) };
  }
}

export async function findAnalytics(project: string): Promise<ContainerState[] | { error: string }> {
  try {
    const { stdout } = await run("docker", psArgs(project));
    return parseContainers(stdout);
  } catch (e) {
    return { error: e instanceof Error ? e.message : String(e) };
  }
}

export async function stopAnalytics(id: string): Promise<void> {
  await run("docker", stopArgs(id));
}

/** Starts analytics and waits for `/eval/recipes` 200, so the owner's stack is left healthy. */
export async function startAnalytics(request: APIRequestContext, id: string, project: string): Promise<void> {
  try {
    await run("docker", startArgs(id));
  } catch (e) {
    throw new Error(restartFailedMessage(id, project, e instanceof Error ? e.message : String(e)));
  }
  const started = Date.now();
  let last = "no response";
  while (Date.now() - started < RESTART_TIMEOUT_MS) {
    const probe = await probeRecipes(request);
    if (probe.ok) {
      return;
    }
    last = probe.status === undefined ? probe.error : String(probe.status);
    await sleep(RESTART_POLL_MS);
  }
  throw new Error(
    restartFailedMessage(id, project, `GET /eval/recipes still ${last} after ${formatElapsed(RESTART_TIMEOUT_MS)}; raise EVAL_RESTART_TIMEOUT_MS`),
  );
}

async function getRun(request: APIRequestContext, id: number): Promise<RunState | null> {
  const res = await request.get(`/eval/runs/${id}`, { failOnStatusCode: false });
  return res.status() === 200 ? ((await res.json()) as RunState) : null;
}

/** Polls until the run is terminal. COMPLETE returns; INCOMPLETE / FAILED / timeout throw (edge cases 6, 7). */
export async function waitRun(request: APIRequestContext, recipe: string, id: number): Promise<RunState> {
  const started = Date.now();
  let last = "unknown";
  while (Date.now() - started < RUN_TIMEOUT_MS) {
    const r = await getRun(request, id);
    if (r) {
      last = r.status;
      const cls = classifyRun(r.status);
      if (cls === "complete") {
        return r;
      }
      if (cls === "failed") {
        throw new Error(runFailedMessage(recipe, id, r.status, r.failure_reason));
      }
    }
    await sleep(RUN_POLL_MS);
  }
  throw new Error(runTimeoutMessage(recipe, id, last, Date.now() - started));
}

/**
 * Waits for A to leave QUEUED, so B shows position 1 (queue_positions counts every QUEUED run;
 * plan PD6). A terminal A means the queue path can't be exercised (edge case 5).
 */
export async function waitLeftQueued(request: APIRequestContext, id: number): Promise<void> {
  const started = Date.now();
  while (Date.now() - started < LEFT_QUEUED_CAP_MS) {
    const r = await getRun(request, id);
    if (r && r.status !== "QUEUED") {
      if (classifyRun(r.status) !== "active") {
        throw new Error(aFinishedBeforeBMessage(id, r.status));
      }
      return;
    }
    await sleep(LEFT_QUEUED_POLL_MS);
  }
  throw new Error(`run #${id} still QUEUED after ${formatElapsed(LEFT_QUEUED_CAP_MS)}; is the analytics executor running?`);
}
