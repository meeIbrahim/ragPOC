# Plan: Center `/eval/*` reverse proxy

**Spec**: .planning/specs/eval-proxy.md
**Epic**: `rag-eval-ui`, feature 1
**Created**: 2026-12-30
**Status**: done (merge 4cc9efc)
**Branch**: `feature/eval-proxy` from `rag_eval` (after the planning-docs commit, task 0), worktree `.worktrees/eval-proxy`

Running `/spartan:plan` is taken as the owner's approval of the spec's test list (P/R/C/W/E/L) and agent defaults A1–A8, as for earlier features.

---

## Stack

Go 1.26 center service (`services/center`), standard library `net/http` and `net/http/httputil`. One line changes in the Vite config (`services/web`). No Kotlin, no database, no Python.

## Facts checked while planning (2026-12-30)

- Router: `internal/httpapi/routes.go` `NewRouter(Deps)` on a `ServeMux`. `/upload/` is already a method-less subtree pattern, and static is mounted at `/` only when `Deps.Static` is set. A `/eval/` subtree is more specific than `/`, so there's no overlap panic.
- Wiring: `cmd/api/main.go` builds `httpapi.Deps` inside the `newServer` closure (lines 193–203). The logger and `cfg` are in scope.
- Config: `internal/config/config.go` `GoConfig` holds the `[go.*]` tables. `Duration` type and `Duration.Std()` exist. `Validate` collects problems with `add(...)`. Python skips `[go]` (`config_reader.py` `_FOREIGN_TABLES = {"go"}`).
- Config tests: `TestDeployConfigsLoad` (`internal/config/config_test.go:480`) loops over `config.compose.toml`, `config.e2e.toml`, `config.faults.toml` and `config.faults-blackhole.toml`, and fails on unknown keys. The repo `config.toml` is loaded by `cmd/api/main_test.go` `TestRepoConfigKeepsTheWorkerDefaults`.
- E2E: `e2e/e2e_test.go` `TestPhase0` runs subtests by name; `centerURL()` is `http://center:8080`. `docker-compose.e2e.yml` defines `analytics` with no ports, and `scripts/e2e.sh` never starts it, so `analytics:8090` fails to resolve or connect inside the e2e network.
- Archtest (`internal/archtest`) only forbids reading the clock outside the `Now` seam. The proxy reads no clock (transport timeouts are fine).
- Analytics `/recipes` worst case is about 5 s (`index_status_deadline_s = 5`, no retries, parallel probes), well under the 15 s `timeout`.
- `make test` runs `go test -race ./...` in center and `npm test && npm run build` in web.

## Plan decisions

- **PD1. W1 is covered by E1 and L1, with no separate unit test.** The router is built inside `run()`'s closure. Extracting it for one unit test would add a seam that gives no coverage E1 lacks: E1 runs the real center binary with `config.e2e.toml` and hits `/eval/recipes`.
- **PD2. Error classification (A3) in code order:**
  1. `r.Context().Err() != nil`: client gone.
  2. `errors.As(err, *net.OpError)` with `Op == "dial"` (this includes DNS and dial timeouts): `503`.
  3. `errors.As(err, net.Error)` with `Timeout()` (`ResponseHeaderTimeout` surfaces as `net/http: timeout awaiting response headers`): `504`.
  4. Otherwise: `503`.

  The P8 table test pins each branch with synthetic errors.
- **PD3. Error body.** `json.Marshal(struct{ Detail string `json:"detail"` })` gives compact `{"detail":"..."}`. Headers `Content-Type: application/json` and `Cache-Control: no-store` are set before `WriteHeader`. The three detail strings are unexported constants in `evalproxy`. Tests compare the literal JSON, so a changed constant fails a test.
- **PD4. Logging.** One `logger.Warn("eval proxy", "method", m, "path", p, "class", "unavailable"|"timeout", "err", err)`; the client-gone case goes to `logger.Debug`. Tests pass a `slog` logger over a buffer to assert P9 (no warn) and that P5 and P7 log once.
- **PD5. Empty URL builds no proxy.** `New` returns a small handler that only writes the not-configured `503`. No `ReverseProxy` and no transport is built, so "no outbound connection" (P6) holds by construction. The test checks the response; code review checks the structure.
- **PD6. P10 port reuse.** `net.Listen("tcp", "127.0.0.1:0")`, record the address, close it, then request (expect `503`), then listen on the same address and serve (expect `200`). Loopback reuse is reliable enough here. If it flakes, retry the second listen up to 3 times within the test.
- **PD7. Transport.** `http.DefaultTransport.(*http.Transport).Clone()` with `ResponseHeaderTimeout = timeout`. The dial timeout keeps the default (about 30 s); a blackholed host is a `503` after that (spec edge 10).
- **PD8. Route docs.** `services/center/docs/` gets a short `eval-proxy.md` (routes, status table, config keys, how to check it by hand), the same style as `docs/phase3-browser.md`. This is the spec's nice-to-have.
- **PD9. Live runs from the worktree.** The compose project is `eval-proxy` (folder name). L1 and L2 bind `8080` and `8090`, so the owner runs `make down` in the main checkout first, and `make demo-reset` in the worktree plus `make stack` in main afterwards (same as #11).
- **PD10. Commits.** Commits happen only with the owner's go. The planning docs (this plan, the spec, the epic, the design screen, tokens and components edits) are one `docs(planning)` commit on `rag_eval` before branching (task 0). `docs/architecture.d2` and `docs/architecture.pdf` (untracked, not from this work) are left alone.

## Components

| Component | Type | Purpose |
|---|---|---|
| `evalproxy.New` | HTTP handler constructor | Builds the reverse proxy or the not-configured handler from `AnalyticsConfig` |
| `evalproxy` error handler | `ReverseProxy.ErrorHandler` | Classifies upstream errors into `503`/`504`/silent (PD2), writes the JSON body (PD3) and logs (PD4) |
| `config.AnalyticsConfig` | Config struct | `[go.analytics]` `url`, `timeout`, validated in `Config.Validate` (A5) |
| `httpapi.Deps.Eval` | Router dependency | Mounted at `/eval/` |

## File locations (new)

| File | Location | Purpose |
|---|---|---|
| `proxy.go` | `services/center/internal/evalproxy/` | `New`, the `Rewrite` func, the transport |
| `errors.go` | `services/center/internal/evalproxy/` | Classification, JSON error writer, detail constants |
| `errors_test.go` | `services/center/internal/evalproxy/` | P5 (body and headers), P8 (classification table) |
| `proxy_test.go` | `services/center/internal/evalproxy/` | P1–P4, P6, P7, P9–P12 |
| `eval_proxy_test.go` | `services/center/e2e/` | E1 (`testEvalProxyDown`) |
| `eval-proxy.md` | `services/center/docs/` | Route and config notes, manual check (PD8) |

## Files to change

| File | What changes | Why |
|---|---|---|
| `services/center/internal/config/config.go` | `AnalyticsConfig{URL string; Timeout Duration}`, `GoConfig.Analytics` (`toml:"analytics"`), A5 checks in `Validate` | A5, D2, D3 |
| `services/center/internal/config/config_test.go` | C1–C4; extend `TestDeployConfigsLoad` with the expected `go.analytics` values per file (C5) | C1–C5 |
| `services/center/cmd/api/main_test.go` | `TestRepoConfigKeepsTheWorkerDefaults` (or a sibling test) checks `config.toml` `go.analytics` = `http://127.0.0.1:8090`, 15 s (C5) | C5 |
| `config.toml` | `[go.analytics] url="http://127.0.0.1:8090" timeout="15s"` | A6, D2 |
| `deploy/config.compose.toml` | `[go.analytics] url="http://analytics:8090" timeout="15s"` | A6 |
| `deploy/config.e2e.toml` | same as compose | A6, E1 |
| `deploy/config.faults.toml`, `deploy/config.faults-blackhole.toml` | `[go.analytics] url=""` | A6 |
| `services/center/internal/httpapi/routes.go` | `Deps.Eval http.Handler`; `mux.Handle("/eval/", d.Eval)` when non-nil | A1 |
| `services/center/internal/httpapi/routes_test.go` | R1, R2 | R1, R2 |
| `services/center/cmd/api/main.go` | `Eval: evalproxy.New(cfg.Go.Analytics, logger)` in `Deps` | A1, PD1 |
| `services/center/e2e/e2e_test.go` | `t.Run("eval_proxy_down", testEvalProxyDown)` | E1 |
| `services/web/vite.config.ts` | `"/eval": api` in `server.proxy` | A7 |

## Tasks

TDD throughout: red test first, then code, one commit per task. Every task ends with `cd services/center && go test -race ./...` green.

### Phase 0: Setup (owner go)

| # | Task | Files |
|---|---|---|
| 0 | With the owner's go: commit the planning docs on `rag_eval` (PD10). Then `git worktree add .worktrees/eval-proxy -b feature/eval-proxy rag_eval` | `.planning/**` |

### Phase 1: Config (depends on 0)

| # | Task | Files |
|---|---|---|
| 1 | `AnalyticsConfig`, `GoConfig.Analytics`, A5 validation. Tests C1–C4 (red, then green) | `internal/config/config.go`, `internal/config/config_test.go` |
| 2 | Add `[go.analytics]` to the compose and e2e configs; extend `TestDeployConfigsLoad` (C5, those two plus faults expecting empty) | `deploy/config.compose.toml`, `deploy/config.e2e.toml`, `internal/config/config_test.go` |
| 3 | Add `[go.analytics]` to the host and faults configs; repo-config check in `cmd/api/main_test.go` (C5) | `config.toml`, `deploy/config.faults.toml`, `deploy/config.faults-blackhole.toml` (+ `cmd/api/main_test.go`, a one-assert addition, 4th file accepted) |

### Phase 2: Proxy package (depends on 1; tasks 4 and 5 are sequential)

| # | Task | Files |
|---|---|---|
| 4 | `errors.go`: detail constants, `writeDetail`, `classify` (PD2, PD3). Tests P5 (writer: body and headers) and P8 (classification table) | `internal/evalproxy/errors.go`, `internal/evalproxy/errors_test.go` |
| 5 | `proxy.go`: `New` (not-configured handler PD5; `ReverseProxy` with `Rewrite` A2, transport PD7, `ErrorHandler` wired to task 4, logging PD4). Tests P1–P4, P6, P7, P9–P12 against `httptest.Server` | `internal/evalproxy/proxy.go`, `internal/evalproxy/proxy_test.go` |

### Phase 3: Router, wiring, dev proxy (depends on 2)

| # | Task | Files |
|---|---|---|
| 6 | `Deps.Eval` and the `/eval/` mount. Tests R1, R2 | `internal/httpapi/routes.go`, `internal/httpapi/routes_test.go` |
| 7 | Wire `evalproxy.New` in `main.go`; add `/eval` to the Vite proxy. Check: `go build ./...`, `go vet`, and `npm run build` in `services/web` | `cmd/api/main.go`, `services/web/vite.config.ts` |

### Phase 4: E2E and docs (depends on 3; tasks 8 and 9 in parallel)

| # | Task | Files |
|---|---|---|
| 8 | `testEvalProxyDown` (E1): `GET {centerURL}/eval/recipes` → `503`, `Content-Type: application/json`, body `{"detail":"evaluation service unavailable"}`; `GET {centerURL}/documents` → `200`. Register it in `TestPhase0`. Run `make e2e` (full; the new subtest adds well under a second) | `e2e/eval_proxy_test.go`, `e2e/e2e_test.go` |
| 9 | `docs/eval-proxy.md` (PD8) | `services/center/docs/eval-proxy.md` |

### Phase 5: Live acceptance and review (depends on 4; owner steps marked)

| # | Task | Files |
|---|---|---|
| 10 | **Owner:** `make down` in the main checkout. Then in the worktree: `make stack`; L1 (`:8080/eval/recipes` vs `:8090/recipes`, `/eval/healthz`); L2 (`docker compose stop analytics` → `503` and `/documents` `200`, the UI loads and one Ask works; `docker compose start analytics` → `200` with no center restart). Record the results in the build notes below | (build notes) |
| 11 | `make test` green in the worktree; code review (`phase-reviewer`); fix rounds | — |
| 12 | **Owner go:** merge `--no-ff` into `rag_eval`, `make test` on the merge, epic row 1 → done, memory update. Teardown: `make demo-reset` in the worktree, `make stack` in main | `.planning/epics/rag-eval-ui.md`, this plan |

### Parallel vs sequential

| Parallel group | Tasks | Why |
|---|---|---|
| A | 2, 3 | Different config files; both need only task 1 |
| B | 8, 9 | Test and docs touch different files |

| Sequential | Depends on | Why |
|---|---|---|
| 1 | 0 | Branch exists |
| 4 | 1 | Imports `config.AnalyticsConfig` |
| 5 | 4 | Uses `classify` and `writeDetail` |
| 6 | 5 | Router test builds a real `evalproxy` handler for R1 (or a stub; either works, a stub keeps R tests independent) |
| 7 | 6 | Needs `Deps.Eval` |
| 8 | 7, 2 | Needs the wired binary and the e2e config |
| 10 | 7, 8 | Live run of the built image |
| 12 | 10, 11 | Owner go after green review |

## Testing plan (spec IDs → tasks)

| Spec ID | What | Task | Level |
|---|---|---|---|
| C1–C4 | Decode and validate `[go.analytics]` | 1 | unit |
| C5 | Shipped configs carry the A6 values | 2, 3 | unit |
| P5 | `503` body, `Content-Type`, `Cache-Control` | 4 (writer), 5 (end to end through a closed port) | unit |
| P8 | Classification: dial and DNS → 503, header timeout → 504, other → 503 | 4 | unit |
| P1–P4 | Forwarding, method and body, query, error pass-through | 5 | unit (httptest) |
| P6 | Not configured → 503, no proxy built | 5 | unit |
| P7 | Slow headers → 504 (50 ms timeout) | 5 | unit |
| P9 | Client cancel: nothing written, upstream cancelled, no warn | 5 | unit |
| P10 | Recovery without restart (PD6) | 5 | unit |
| P11 | Prefix strip, `RawPath` kept | 5 | unit |
| P12 | `X-Forwarded-*` set | 5 | unit |
| R1, R2 | Mount, no collision with other routes, bare `/eval` | 6 | unit |
| W1 | Wiring | 8 (E1), 10 (L1) (PD1) | e2e, live |
| E1 | Analytics down → 503 while `/documents` 200 | 8 | e2e |
| L1, L2 | Live compose | 10 | manual |

Spec edge cases → tests: 1 → P10, L2; 2 → not testable deterministically, documented only (spec says no special handling); 3 → P9; 4 → P4 (upstream 503/500); 5 → covered by the checked 5 s bound, no test; 6 → P11; 7 → R1; 8 → P4 (405); 9 → C3; 10 → P8 (synthetic dial timeout).

No data-layer tests (no database) and no UI tests (the UI is #3 onward). The Vite change is checked by `npm run build` and by L2 only if run through `npm run dev` (optional).

## Gate 2

**Architecture**
- [x] Follows existing patterns: a handler package per concern (`upload`, `ask`, `documents`, `webui` → `evalproxy`), wired through `httpapi.Deps`, config in `GoConfig` with `Validate`.
- [x] Layering: router → handler → upstream HTTP. No store, no other packages touched.
- [x] Directories match the conventions (`internal/<pkg>`, `e2e/`, `docs/`).

**Task breakdown**
- [x] All files to change are listed (12 rows).
- [x] All new files are listed (6).
- [x] Tasks are small: one concern each, ≤ 3 files. Task 3 touches a 4th file for one assert, accepted and noted.
- [x] Dependencies are explicit; parallel groups are marked.

**Testing**
- [x] Data layer: not applicable (no database).
- [x] Business logic: classification, writer, validation (P5, P8, C1–C4).
- [x] API and integration: P1–P12 via httptest, R1–R2, E1, L1–L2.
- [x] UI: not applicable in this feature.
- [x] Spec edge cases mapped (table above).

**Gate 2: PASSED** (2026-12-30).

## Build notes

Built 2026-12-30 in `.worktrees/eval-proxy`. Planning docs committed on `rag_eval` first (`95f6648`).

**Commits:** `f976102` config, `edbb952` evalproxy, `a75cdfd` router + main + Vite, `ee77ad7` e2e + docs, `50bf277` trunk test fix, `fd10684` recipe-b config, `92bf5a6` review round 1.

**Deviations (reviewer accepted all):**
- `evalproxy.New` returns `(http.Handler, error)` (A1 said `http.Handler`): main fails at startup instead of panicking.
- Spec edge 7 was wrong. With only `/eval/` registered, ServeMux 307-redirects a bare `/eval` into the proxy, so `routes.go` registers exact `/eval` to the static handler (404 without a UI).
- The C5 host-config check went into `config_test.go` `TestLoadRealConfig`, not `cmd/api/main_test.go`.
- Missed in the plan: `scripts/e2e.sh` lists scenarios explicitly (`indexed eval_proxy_down` added); `deploy/config.recipe-b.toml` must mirror compose (analytics test R1), so it got `[go.analytics]` too, plus `TestRecipeBConfigAnalytics`.

**Trunk was red before this branch** (since epic 3 #9/#10): center `TestLoadEveryDeployConfig` and rag-service `test_config_reader`, `test_config_hardening`, `test_fingerprint` T6 globbed `deploy/*.toml` and hit `analytics.compose.toml`; T6 also pinned recipe A's fingerprint for `config.recipe-b.toml`. Fixed: globs narrowed to `config.*.toml`, T6 pins `RECIPE_B_FINGERPRINT = "18285e2cd920"`.

**Gates:**
- Mutation checks on evalproxy (RawPath strip, client-gone, dial branch): each caught.
- `make test` green (center Go, rag-service 1009, analytics 1323, web 240).
- `make e2e`: 14/14 before E1 existed; `make e2e SCENARIOS=eval_proxy_down` PASS.
- Review (phase-reviewer) round 1: PASS, 0 HIGH/MEDIUM. LOW fixes in `92bf5a6`: TLS handshake timeout classed 503, checked `DefaultTransport` assertion, `errors.New`, recipe-b test, two doc sentences.

**Live acceptance (2026-12-30, stack `eval-proxy`; the stale `eval-compare` stack, whose worktree folder was already gone, was brought down first with the owner's OK):**
- L1 PASS: `:8080/eval/recipes` and `:8090/recipes` both 200 with identical bodies (494 bytes; A reachable, B not started); `/eval/healthz` 200 `{"status":"ok"}`; `/eval/runs/999999` 404 passes analytics' body through; bare `/eval` 404.
- L2 PASS: `docker compose stop analytics` gives 503 `{"detail":"evaluation service unavailable"}` with `application/json` and `no-store`; `/documents` 200, `/` 200, Ask streamed to `done`. After `start analytics`, 200 on the second poll; center RestartCount 0.

**Observations for #3 (not fixed):**
- Inside compose a stopped `analytics` fails DNS ("server misbehaving") only after about 8 s, so the 503 takes about 8 s (E1 took 8 s too). The SPA's first "unavailable" state appears after about 8 s. Classification is correct.
- The warn log's `path` is the upstream path (`/recipes`), because ReverseProxy hands ErrorHandler the outbound request.
