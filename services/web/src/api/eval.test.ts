import { afterEach, describe, expect, test, vi } from "vitest";
import { fakeFetch, json, networkError } from "../test/fakeFetch";
import {
  cancelRun,
  EvalError,
  getCompare,
  getQuestions,
  getRecipes,
  getRun,
  listRuns,
  triggerRun,
  type EvalErrorKind,
} from "./eval";

afterEach(() => {
  vi.unstubAllGlobals();
});

const run = { id: 7, recipe: "baseline", status: "QUEUED", queue_position: 1 };

async function caught(p: Promise<unknown>): Promise<EvalError> {
  try {
    await p;
  } catch (e) {
    expect(e).toBeInstanceOf(EvalError);
    return e as EvalError;
  }
  throw new Error("expected the call to reject");
}

describe("C1 requests", () => {
  test("each function sends the right method, path and query", async () => {
    const { calls } = fakeFetch((call) => {
      if (call.url === "/eval/recipes") {
        return json(200, { current_golden_version: "v1", recipes: [] });
      }
      if (call.url.startsWith("/eval/runs?")) {
        return json(200, { runs: [] });
      }
      if (call.url === "/eval/runs/7/questions") {
        return json(200, { run_id: 7, questions: [] });
      }
      if (call.url === "/eval/runs/7/cancel") {
        return json(200, { id: 7, cancelled: true });
      }
      if (call.url === "/eval/runs/7") {
        return json(200, run);
      }
      if (call.url === "/eval/runs" && call.method === "POST") {
        return json(202, { ...run, created: true });
      }
      if (call.url.startsWith("/eval/compare?")) {
        return json(200, { a: { id: 3 }, b: { id: 4 } });
      }
      throw new Error(`unexpected ${call.method} ${call.url}`);
    });

    expect((await getRecipes()).currentGoldenVersion).toBe("v1");
    expect(await listRuns("recipe b&c")).toEqual([]);
    expect((await getRun(7)).id).toBe(7);
    expect((await getQuestions(7)).runId).toBe(7);
    expect((await triggerRun("baseline")).created).toBe(true);
    await expect(cancelRun(7)).resolves.toBeUndefined();
    expect((await getCompare(3, 4)).b.id).toBe(4);

    expect(calls.map((c) => `${c.method} ${c.url}`)).toEqual([
      "GET /eval/recipes",
      "GET /eval/runs?recipe=recipe+b%26c",
      "GET /eval/runs/7",
      "GET /eval/runs/7/questions",
      "POST /eval/runs",
      "POST /eval/runs/7/cancel",
      "GET /eval/compare?a=3&b=4",
    ]);
    expect(calls[4]?.body).toEqual({ recipe: "baseline" });
  });

  test("triggerRun sends a JSON body with Content-Type application/json", async () => {
    const fn = vi.fn(async () => json(202, { ...run, created: false }));
    vi.stubGlobal("fetch", fn);
    await triggerRun("baseline");
    const init = (fn.mock.calls[0] as unknown as [string, RequestInit])[1];
    expect(init.method).toBe("POST");
    expect(new Headers(init.headers).get("Content-Type")).toBe("application/json");
    expect(init.body).toBe(JSON.stringify({ recipe: "baseline" }));
  });

  test("the caller's signal is passed to fetch", async () => {
    const { calls } = fakeFetch(() => json(200, { recipes: [] }));
    const ctrl = new AbortController();
    await getRecipes(ctrl.signal);
    expect(calls[0]?.signal).toBe(ctrl.signal);
  });

  test("an empty-string recipe is sent as is (analytics answers 422)", async () => {
    const { calls } = fakeFetch(() =>
      json(422, { detail: [{ loc: ["body", "recipe"], msg: "String should have at least 1 character" }] }),
    );
    const e = await caught(triggerRun(""));
    expect(calls[0]?.body).toEqual({ recipe: "" });
    expect(e.kind).toBe("invalid");
    await caught(listRuns(""));
    expect(calls[1]?.url).toBe("/eval/runs?recipe=");
  });

  test("G1 listRuns() with no recipe sends no query (every recipe's runs, eval-ui-compare)", async () => {
    const { calls } = fakeFetch(() => json(200, { runs: [] }));
    const ctrl = new AbortController();
    expect(await listRuns(undefined, ctrl.signal)).toEqual([]);
    await listRuns("a");
    expect(calls.map((c) => c.url)).toEqual(["/eval/runs", "/eval/runs?recipe=a"]);
    expect(calls[0]?.signal).toBe(ctrl.signal);
  });
});

describe("C2 error kinds", () => {
  const cases: [number, Response | (() => Response), EvalErrorKind, string][] = [
    [503, () => json(503, { detail: "evaluation service unavailable" }), "unavailable", "evaluation service unavailable"],
    [504, () => json(504, { detail: "evaluation service timed out" }), "unavailable", "evaluation service timed out"],
    [404, () => json(404, { detail: "run 42 not found" }), "notFound", "run 42 not found"],
    [409, () => json(409, { detail: "runs are not comparable: k" }), "conflict", "runs are not comparable: k"],
    [400, () => json(400, { detail: "bad request" }), "invalid", "bad request"],
    [
      422,
      () => json(422, { detail: [{ loc: ["query", "a"], msg: "Input should be a valid integer", type: "int_parsing" }] }),
      "invalid",
      "Input should be a valid integer",
    ],
    [500, () => json(500, { detail: "stored records unreadable for run 7" }), "server", "stored records unreadable for run 7"],
    [
      502,
      () => new Response("<html><body>Bad Gateway</body></html>", { status: 502, headers: { "Content-Type": "text/html" } }),
      "server",
      "HTTP 502",
    ],
  ];

  test.each(cases)("%i maps to its kind, status and message", async (status, respond, kind, message) => {
    fakeFetch(() => (typeof respond === "function" ? respond() : respond));
    const e = await caught(getRun(42));
    expect(e.kind).toBe(kind);
    expect(e.status).toBe(status);
    expect(e.message).toBe(message);
    expect(e.name).toBe("EvalError");
  });

  test("an error with no body or an odd detail shape falls back to HTTP <status>", async () => {
    fakeFetch(() => new Response(null, { status: 500 }));
    expect((await caught(getRecipes())).message).toBe("HTTP 500");
    fakeFetch(() => json(404, { detail: { nested: true } }));
    expect((await caught(getRecipes())).message).toBe("HTTP 404");
    fakeFetch(() => json(409, { error: "no detail key" }));
    expect((await caught(getRecipes())).message).toBe("HTTP 409");
  });
});

describe("C3 422 list detail", () => {
  test("the msg values are joined with '; '", async () => {
    fakeFetch(() =>
      json(422, {
        detail: [
          { loc: ["query", "a"], msg: "Input should be a valid integer" },
          { loc: ["query", "b"], msg: "Field required" },
        ],
      }),
    );
    expect((await caught(getCompare(1, 2))).message).toBe("Input should be a valid integer; Field required");
  });

  test("a list with no msg values falls back to HTTP 422", async () => {
    fakeFetch(() => json(422, { detail: [{ loc: ["query", "a"] }, "text"] }));
    const e = await caught(getCompare(1, 2));
    expect(e.message).toBe("HTTP 422");
    expect(e.message).not.toContain("[object Object]");
  });
});

describe("C4 network", () => {
  test("fetch rejecting gives network with no status", async () => {
    fakeFetch(() => networkError());
    const e = await caught(getRecipes());
    expect(e.kind).toBe("network");
    expect(e.status).toBeUndefined();
    expect(e.message).toBe("Couldn't reach the evaluation service.");
  });

  test("a 2xx with a cut-off JSON body gives network and keeps the status", async () => {
    fakeFetch(() => new Response('{"current_golden_version": "v1", "reci', { status: 200 }));
    const e = await caught(getRecipes());
    expect(e.kind).toBe("network");
    expect(e.status).toBe(200);
    expect(e.message).toBe("Couldn't reach the evaluation service.");
  });
});

describe("C5 aborted", () => {
  test("an aborted signal gives aborted", async () => {
    fakeFetch(() => json(200, { recipes: [] }));
    const ctrl = new AbortController();
    ctrl.abort();
    const e = await caught(getRecipes(ctrl.signal));
    expect(e.kind).toBe("aborted");
  });

  test("an abort while the request is in flight gives aborted", async () => {
    const ctrl = new AbortController();
    vi.stubGlobal(
      "fetch",
      vi.fn(
        (_url: string, init?: RequestInit) =>
          new Promise<Response>((_resolve, reject) => {
            init?.signal?.addEventListener("abort", () =>
              reject(new DOMException("The operation was aborted.", "AbortError")),
            );
          }),
      ),
    );
    const p = getRun(7, ctrl.signal);
    ctrl.abort();
    expect((await caught(p)).kind).toBe("aborted");
  });
});

describe("C5 aborted, whatever fetch rejects with", () => {
  test("a custom abort reason still gives aborted", async () => {
    const ctrl = new AbortController();
    vi.stubGlobal(
      "fetch",
      vi.fn(
        (_url: string, init?: RequestInit) =>
          new Promise<Response>((_resolve, reject) => {
            init?.signal?.addEventListener("abort", () => reject(init.signal?.reason));
          }),
      ),
    );
    const p = getRun(7, ctrl.signal);
    ctrl.abort(new Error("navigated away"));
    expect((await caught(p)).kind).toBe("aborted");
  });

  test("an abort during a non-2xx body read gives aborted", async () => {
    const ctrl = new AbortController();
    const body = new ReadableStream<Uint8Array>({
      start(c) {
        ctrl.signal.addEventListener("abort", () => c.error(new DOMException("aborted", "AbortError")));
      },
    });
    vi.stubGlobal(
      "fetch",
      vi.fn(async () => new Response(body, { status: 503 })),
    );
    const p = getRun(7, ctrl.signal);
    await Promise.resolve();
    ctrl.abort();
    expect((await caught(p)).kind).toBe("aborted");
  });
});

describe("C6 cancelRun", () => {
  test("resolves on 200 {id, cancelled}", async () => {
    fakeFetch(() => json(200, { id: 7, cancelled: true }));
    await expect(cancelRun(7)).resolves.toBeUndefined();
  });

  test("a 409 gives conflict with its detail", async () => {
    fakeFetch(() => json(409, { detail: "run 7 is COMPLETE and cannot be cancelled" }));
    const e = await caught(cancelRun(7));
    expect(e.kind).toBe("conflict");
    expect(e.status).toBe(409);
    expect(e.message).toBe("run 7 is COMPLETE and cannot be cancelled");
  });
});
