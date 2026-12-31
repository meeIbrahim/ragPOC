// Pure rules for the slice 1d acceptance (plan eval-ui-acceptance PD9): preflight problems, run
// status classes, docker arguments and failure messages. No Playwright or Node I/O here, so vitest
// covers it (checks.test.ts); stack.ts does the I/O.

export const RECIPE_A = process.env.EVAL_RECIPE_A ?? "recipe-a";
export const RECIPE_B = process.env.EVAL_RECIPE_B ?? "recipe-b";

/** The fields of a `/eval/recipes` entry the preflight reads (wire names). */
export interface RecipeLite {
  name: string;
  configured: boolean;
  reachable: boolean | null;
  probe_error: string | null;
  active_run: { id: number; status: string } | null;
}

export type RecipesProbe = { ok: true; recipes: RecipeLite[] } | { ok: false; status?: number; error: string };

export interface ContainerState {
  id: string;
  state: string;
}

export interface PreflightInput {
  baseURL: string;
  project: string | undefined;
  recipes: RecipesProbe;
  /** null: not checked (center was down, or no project). */
  containers: ContainerState[] | { error: string } | null;
}

export const NO_PROJECT = "set COMPOSE_PROJECT_NAME or run make web-acceptance";

/** Everything that stops the acceptance before a run is triggered (spec A5, edge cases 1 to 4). */
export function preflightProblems({ baseURL, project, recipes, containers }: PreflightInput): string[] {
  if (!project) {
    return [NO_PROJECT];
  }
  if (!recipes.ok) {
    if (recipes.status !== undefined) {
      return [`GET ${baseURL}/eval/recipes returned ${recipes.status}: ${recipes.error}. Is analytics up? Start the stack with make stack-b`];
    }
    return [`center not reachable on ${baseURL} (${recipes.error}): start the stack with make stack-b`];
  }

  const out: string[] = [];
  for (const name of [RECIPE_A, RECIPE_B]) {
    const r = recipes.recipes.find((x) => x.name === name);
    if (!r || !r.configured) {
      out.push(`recipe ${name} not configured: start the stack with make stack-b`);
      continue;
    }
    if (r.reachable !== true) {
      out.push(`recipe ${name} unreachable${r.probe_error ? ` (${r.probe_error})` : ""}: start the stack with make stack-b`);
      continue;
    }
    if (r.active_run) {
      out.push(
        `recipe ${name} has run #${r.active_run.id} ${r.active_run.status}: cancel it in the UI or wait for it to finish (the acceptance never cancels runs)`,
      );
    }
  }

  if (containers !== null) {
    if ("error" in containers) {
      out.push(`docker ps failed for compose project ${project}: ${containers.error}`);
    } else if (containers.length === 0) {
      out.push(`no analytics container in compose project ${project}: run make web-acceptance from the checkout whose stack is up`);
    } else if (containers.length > 1) {
      out.push(`${containers.length} analytics containers in compose project ${project}; expected exactly 1`);
    } else if (containers[0]?.state !== "running") {
      out.push(`analytics in compose project ${project} is ${containers[0]?.state}, not running`);
    }
  }
  return out;
}

const ACTIVE = new Set(["QUEUED", "PREPARING", "COLLECTING", "SCORING"]);

/** Unknown statuses count as failed, like the SPA (eval-ui-shell A-defaults). */
export function classifyRun(status: string): "active" | "complete" | "failed" {
  if (ACTIVE.has(status)) {
    return "active";
  }
  return status === "COMPLETE" ? "complete" : "failed";
}

// Container lookup by compose labels: `docker compose -p` needs a compose file and the app profile
// (plan PD2). Arrays go to execFile, so no shell parses them.
export function psArgs(project: string): string[] {
  return [
    "ps",
    "-a",
    "--no-trunc",
    "--format",
    "{{.ID}} {{.State}}",
    "--filter",
    `label=com.docker.compose.project=${project}`,
    "--filter",
    "label=com.docker.compose.service=analytics",
  ];
}

export const stopArgs = (id: string): string[] => ["stop", id];
export const startArgs = (id: string): string[] => ["start", id];

export function parseContainers(stdout: string): ContainerState[] {
  return stdout
    .split("\n")
    .map((l) => l.trim())
    .filter((l) => l !== "")
    .map((l) => {
      const [id = "", state = ""] = l.split(/\s+/);
      return { id, state };
    });
}

export function formatElapsed(ms: number): string {
  const total = Math.floor(ms / 1000);
  return `${Math.floor(total / 60)}m${total % 60}s`;
}

export function runTimeoutMessage(recipe: string, id: number, lastStatus: string, elapsedMs: number): string {
  return `run #${id} (${recipe}) still ${lastStatus} after ${formatElapsed(elapsedMs)}; raise EVAL_RUN_TIMEOUT_MS for slow cold indexes`;
}

export function runFailedMessage(recipe: string, id: number, status: string, reason: string | null): string {
  return `run #${id} (${recipe}) ended ${status}: ${reason ?? "no failure_reason"}`;
}

export function restartFailedMessage(id: string, project: string, detail: string): string {
  return `analytics restart failed in compose project ${project} (${detail}); restart it by hand: docker start ${id}`;
}

export function aFinishedBeforeBMessage(id: number, status: string): string {
  return `A finished before B was queued (run #${id} already ${status}); queue path not exercised`;
}
