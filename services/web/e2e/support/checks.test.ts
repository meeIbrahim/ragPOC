import { describe, expect, it } from "vitest";
import {
  type ContainerState,
  type RecipeLite,
  type RecipesProbe,
  RECIPE_A,
  RECIPE_B,
  aFinishedBeforeBMessage,
  classifyRun,
  formatElapsed,
  parseContainers,
  preflightProblems,
  psArgs,
  restartFailedMessage,
  runFailedMessage,
  runTimeoutMessage,
  startArgs,
  stopArgs,
} from "./checks";

// Pure helpers behind e2e/slice-1d.spec.ts (plan eval-ui-acceptance PD9, tests H1-H8).

const BASE = "http://localhost:8080";
const PROJECT = "eval-ui-acceptance";

function recipe(name: string, over: Partial<RecipeLite> = {}): RecipeLite {
  return { name, configured: true, reachable: true, probe_error: null, active_run: null, ...over };
}

function ok(recipes: RecipeLite[]): RecipesProbe {
  return { ok: true, recipes };
}

const RUNNING: ContainerState[] = [{ id: "abc123", state: "running" }];

function problems(over: Partial<Parameters<typeof preflightProblems>[0]> = {}) {
  return preflightProblems({
    baseURL: BASE,
    project: PROJECT,
    recipes: ok([recipe(RECIPE_A), recipe(RECIPE_B)]),
    containers: RUNNING,
    ...over,
  });
}

describe("preflightProblems", () => {
  it("H1: A and B reachable, no active run, one running analytics: no problems", () => {
    expect(problems()).toEqual([]);
  });

  it("H2: center unreachable names the base URL and make stack-b, and nothing else", () => {
    const out = problems({ recipes: { ok: false, error: "connect ECONNREFUSED 127.0.0.1:8080" }, containers: null });
    expect(out).toHaveLength(1);
    expect(out[0]).toContain(`center not reachable on ${BASE}`);
    expect(out[0]).toContain("make stack-b");
    expect(out[0]).toContain("ECONNREFUSED");
  });

  it("H2: a non-200 from /eval/recipes is reported with its status", () => {
    const out = problems({ recipes: { ok: false, status: 503, error: "analytics unavailable" }, containers: null });
    expect(out).toHaveLength(1);
    expect(out[0]).toContain("503");
    expect(out[0]).toContain("/eval/recipes");
  });

  it("H3: B missing names B and make stack-b", () => {
    const out = problems({ recipes: ok([recipe(RECIPE_A)]) });
    expect(out).toHaveLength(1);
    expect(out[0]).toContain(`recipe ${RECIPE_B} not configured`);
    expect(out[0]).toContain("make stack-b");
  });

  it("H3: B not configured names B", () => {
    const out = problems({ recipes: ok([recipe(RECIPE_A), recipe(RECIPE_B, { configured: false, reachable: null })]) });
    expect(out).toEqual([expect.stringContaining(`recipe ${RECIPE_B} not configured`)]);
  });

  it("H3: B unreachable names B and its probe_error", () => {
    const out = problems({
      recipes: ok([recipe(RECIPE_A), recipe(RECIPE_B, { reachable: false, probe_error: "connection refused" })]),
    });
    expect(out).toHaveLength(1);
    expect(out[0]).toContain(`recipe ${RECIPE_B} unreachable`);
    expect(out[0]).toContain("connection refused");
  });

  it("H3: reachable null (not probed yet) counts as not reachable", () => {
    const out = problems({ recipes: ok([recipe(RECIPE_A, { reachable: null }), recipe(RECIPE_B)]) });
    expect(out).toEqual([expect.stringContaining(`recipe ${RECIPE_A} unreachable`)]);
  });

  it("H4: an active run names the recipe, run id and status, and says runs are never cancelled", () => {
    const out = problems({
      recipes: ok([recipe(RECIPE_A, { active_run: { id: 12, status: "QUEUED" } }), recipe(RECIPE_B)]),
    });
    expect(out).toHaveLength(1);
    expect(out[0]).toContain(RECIPE_A);
    expect(out[0]).toContain("run #12");
    expect(out[0]).toContain("QUEUED");
    expect(out[0]).toContain("never cancels");
  });

  it("H4: problems on both recipes are all listed", () => {
    const out = problems({
      recipes: ok([
        recipe(RECIPE_A, { active_run: { id: 3, status: "COLLECTING" } }),
        recipe(RECIPE_B, { reachable: false, probe_error: null }),
      ]),
    });
    expect(out).toHaveLength(2);
  });

  it("H5: no analytics container for the project names the project", () => {
    const out = problems({ containers: [] });
    expect(out).toEqual([expect.stringContaining(`no analytics container in compose project ${PROJECT}`)]);
  });

  it("H5: more than one analytics container names the project", () => {
    const out = problems({ containers: [...RUNNING, { id: "def456", state: "running" }] });
    expect(out).toEqual([expect.stringContaining(PROJECT)]);
    expect(out[0]).toContain("2");
  });

  it("H5: an analytics container that is not running names its state", () => {
    const out = problems({ containers: [{ id: "abc123", state: "exited" }] });
    expect(out).toEqual([expect.stringContaining("exited")]);
    expect(out[0]).toContain(PROJECT);
  });

  it("H5: docker failing is reported", () => {
    const out = problems({ containers: { error: "Cannot connect to the Docker daemon" } });
    expect(out).toEqual([expect.stringContaining("Cannot connect to the Docker daemon")]);
  });

  it("H5: missing COMPOSE_PROJECT_NAME stops before anything else", () => {
    const out = problems({ project: undefined, containers: null });
    expect(out).toEqual(["set COMPOSE_PROJECT_NAME or run make web-acceptance"]);
    expect(problems({ project: "", containers: null })).toEqual(["set COMPOSE_PROJECT_NAME or run make web-acceptance"]);
  });
});

describe("classifyRun", () => {
  it("H6: maps every status, unknown is failed", () => {
    for (const s of ["QUEUED", "PREPARING", "COLLECTING", "SCORING"]) {
      expect(classifyRun(s)).toBe("active");
    }
    expect(classifyRun("COMPLETE")).toBe("complete");
    expect(classifyRun("INCOMPLETE")).toBe("failed");
    expect(classifyRun("FAILED")).toBe("failed");
    expect(classifyRun("EXPLODED")).toBe("failed");
  });
});

describe("docker args", () => {
  it("H7: ps filters on both compose labels and prints id and state", () => {
    const args = psArgs(PROJECT);
    expect(args[0]).toBe("ps");
    expect(args).toContain("-a");
    expect(args).toContain(`label=com.docker.compose.project=${PROJECT}`);
    expect(args).toContain("label=com.docker.compose.service=analytics");
    expect(args.join(" ")).toContain("{{.ID}} {{.State}}");
  });

  it("H7: stop and start take only the id, as one array element", () => {
    expect(stopArgs("abc123")).toEqual(["stop", "abc123"]);
    expect(startArgs("abc123")).toEqual(["start", "abc123"]);
    // execFile passes each element verbatim; nothing here is parsed by a shell.
    expect(stopArgs("a; rm -rf x")).toEqual(["stop", "a; rm -rf x"]);
  });

  it("H7: parseContainers reads one container per line and skips blanks", () => {
    expect(parseContainers("abc123 running\n\ndef456 exited\n")).toEqual([
      { id: "abc123", state: "running" },
      { id: "def456", state: "exited" },
    ]);
    expect(parseContainers("")).toEqual([]);
  });
});

describe("messages", () => {
  it("H8: formatElapsed is XmYs", () => {
    expect(formatElapsed(0)).toBe("0m0s");
    expect(formatElapsed(252_400)).toBe("4m12s");
    expect(formatElapsed(15 * 60 * 1000)).toBe("15m0s");
  });

  it("H8: run timeout names the run, last status, elapsed time and the env var", () => {
    const m = runTimeoutMessage(RECIPE_A, 7, "PREPARING", 15 * 60 * 1000);
    expect(m).toContain("run #7");
    expect(m).toContain(RECIPE_A);
    expect(m).toContain("PREPARING");
    expect(m).toContain("15m0s");
    expect(m).toContain("EVAL_RUN_TIMEOUT_MS");
  });

  it("H8: run failed names status and failure_reason", () => {
    const m = runFailedMessage(RECIPE_B, 8, "INCOMPLETE", "recipe recipe-b timed out on 3 questions");
    expect(m).toContain("run #8");
    expect(m).toContain("INCOMPLETE");
    expect(m).toContain("timed out on 3 questions");
    expect(runFailedMessage(RECIPE_B, 8, "FAILED", null)).toContain("no failure_reason");
  });

  it("H8: restart failure gives the exact docker start command and project", () => {
    const m = restartFailedMessage("abc123", PROJECT, "GET /eval/recipes still 503 after 60s");
    expect(m).toContain("docker start abc123");
    expect(m).toContain(PROJECT);
    expect(m).toContain("still 503");
  });

  it("H8: A finished before B was queued", () => {
    const m = aFinishedBeforeBMessage(7, "COMPLETE");
    expect(m).toContain("A finished before B was queued");
    expect(m).toContain("queue path not exercised");
    expect(m).toContain("run #7");
  });
});
