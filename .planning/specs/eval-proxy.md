# Spec: Center `/eval/*` reverse proxy

**Created**: 2026-12-30
**Status**: done (merge 4cc9efc)
**Author**: Muhammad Ibrahim
**Epic**: `rag-eval-ui`, feature 1
**Source**: epic brief #1; PRD rev 3.1 S12, section 5 diagram ("`/eval/*` reverse proxy, 503 if analytics down"), section 9 last bullet, section 10 row "Analytics service down"; design `.planning/design/screens/rag-eval-ui.md` §3.3 (503 states)
**Size**: S (about 0.5–1 day)

---

## Problem

The analytics API listens on `127.0.0.1:8090`, and the SPA is served by center on `:8080`. The browser can't call analytics without a second origin and CORS, and PRD S12 makes center the single entry point for the UI. Center has no `/eval/*` route, so no Evaluation screen (#3–#8) can load data. When analytics is down there is also no defined answer, and the UI couldn't tell "analytics down" from "bad request".

## Goal

- Every request to `/eval/<path>?<query>` on center reaches analytics as `/<path>?<query>`, with the same method, headers and body. Analytics' response (status, headers, body) comes back unchanged.
- When analytics is unreachable, `/eval/*` answers `503` with a JSON body. Upload, documents, Ask and the static UI keep working (PRD section 10).
- When analytics accepts the connection but doesn't answer in time, `/eval/*` answers `504`. It does not hang.
- No center restart is needed when analytics stops and starts again.

## User stories

1. **As the SPA (features #3–#8)**, I want to call `/eval/recipes`, `/eval/runs`, `/eval/runs/{id}`, `/eval/runs/{id}/questions`, `/eval/runs/{id}/cancel` and `/eval/compare` on my own origin, so I need no CORS and no second base URL.
2. **As a demo presenter**, I want the Ask tab to keep working when analytics is down, and the Evaluation tab to show "Evaluation service unavailable" rather than a broken page.
3. **As the eval owner**, I want to restart analytics (for example after a config change) without restarting center.
4. **As the SPA**, I want every error under `/eval/*` in one JSON shape (`{"detail": "..."}`), whether it comes from analytics or from center, so the eval client has one parser.

## Owner decisions (Q&A 2026-12-30)

- **D1. Center's own error body is JSON.** `{"detail": "<text>"}` with `Content-Type: application/json` and `Cache-Control: no-store`. This matches analytics' error shape (`app.py`: `{"detail": error.message}`). Center's other routes keep their plain-text `http.Error` bodies.
- **D2. Empty `[go.analytics].url` means "not configured", not "no route".** `/eval/*` stays mounted and answers `503` with `"evaluation service not configured"`, and no outbound connection is attempted. The host `config.toml` defaults `url` to `http://127.0.0.1:8090`, where `make run_analytics` binds.
- **D3. Slow upstream is a `504`.** A new `[go.analytics].timeout` (shipped default `"15s"`) bounds the wait for analytics' response headers. When it expires, center answers `504` `"evaluation service timed out"`. Refused, failed or unresolvable connections stay `503`. The SPA treats `504` like `503` (design §3.3).

## Agent defaults (owner may veto)

- **A1. Package and mount.** New package `services/center/internal/evalproxy` exports `New(cfg config.AnalyticsConfig, logger *slog.Logger) http.Handler`. `httpapi.Deps` gains `Eval http.Handler`, and `NewRouter` mounts it at `/eval/` (a subtree pattern with no method, like `/upload/`). Only `/eval/...` is proxied. A bare `/eval` falls through to the static handler like any unknown path.
- **A2. Forwarding.** Uses `httputil.ReverseProxy` with `Rewrite`: `SetURL(target)`, the `/eval` prefix stripped from both `Path` and `RawPath` (so encoded segments survive), the query kept as is, and `SetXForwarded()`. Hop-by-hop headers are handled by the standard library. Responses stream (no buffering), which matters for a large `/questions` body.
- **A3. Error classification**, in the proxy's `ErrorHandler`:
  - The client went away (`r.Context().Err() != nil`): write nothing and log at debug.
  - A connection-phase failure (a `*net.OpError` with `Op == "dial"`, DNS failure, refused, reset before any response): `503` `"evaluation service unavailable"`.
  - The response-header timeout: `504` `"evaluation service timed out"`.
  - Anything else: `503` `"evaluation service unavailable"`.

  Every case except the client leaving logs one warn line with method, path and error class (not the request body).
- **A4. Transport.** A dedicated `*http.Transport` cloned from `http.DefaultTransport`, with `ResponseHeaderTimeout = timeout` and the default dial and idle settings. No retries: `POST /runs` is not safe to retry blindly. Analytics makes it idempotent per recipe, but center shouldn't depend on that.
- **A5. Config validation**, in `Config.Validate`:
  - An empty `url` is valid, and then `timeout` is ignored.
  - A non-empty `url` must parse as an absolute `http` or `https` URL with a host, no user info, no query or fragment, and a path that is empty or `/`.
  - When `url` is set, `timeout` must be > 0.

  Each failure gets its own message, in the style of the existing `go.*` checks.
- **A6. Config files.**
  - `config.toml` (host): `[go.analytics] url="http://127.0.0.1:8090"`, `timeout="15s"`.
  - `deploy/config.compose.toml`: `url="http://analytics:8090"`, `timeout="15s"`.
  - `deploy/config.e2e.toml`: `url="http://analytics:8090"`, `timeout="15s"`. The e2e stack never starts analytics (`scripts/e2e.sh`), so this gives a real "analytics down" path for E1.
  - `deploy/config.faults*.toml`: `url=""` (not configured).

  Python ignores `[go.*]` tables (`config_reader.py` `_FOREIGN_TABLES`), so recipe configs are untouched.
- **A7. Dev server.** `services/web/vite.config.ts` adds `"/eval": api` to the proxy list, so `npm run dev` reaches analytics through center like the built UI does.
- **A8. No startup dependency.** Center does not probe analytics at startup and does not add analytics to its compose `depends_on`. One is down, the other is fine.

## Requirements

### Must have

- `/eval/` subtree proxied to `[go.analytics].url` with the prefix stripped, method, query, headers and body preserved, and analytics' status, headers and body returned unchanged, including its own 4xx and 5xx (A1, A2).
- `503` JSON when analytics is unreachable (D1, A3), and `503` JSON "not configured" when `url` is empty (D2).
- `504` JSON after `[go.analytics].timeout` with no response headers (D3).
- New `[go.analytics]` config table with validation (A5), and all shipped config files updated (A6).
- Upload, documents, Ask and the static UI keep working when analytics is down or not configured.
- Vite dev proxy entry for `/eval` (A7).

### Nice to have

- `/eval` added to the center README's route list, if one exists.

### Out of scope

- Auth, rate limiting, caching, CORS.
- Rewriting or sanitising response bodies (sanitising internal hosts in error text is #2, in analytics).
- Retries, circuit breaking, health checks or a cached "analytics is down" flag. Every request tries the upstream.
- A request body size cap (analytics validates its own small bodies).
- Proxying anything other than analytics, or a registry-driven upstream (slice 2).
- SPA handling of `503`/`504` (#3).

## Data Model

None. No tables or migrations.

## API Changes

All under center (`:8080`). Analytics' API itself is unchanged by this feature.

| Center request | Forwarded to analytics | Center returns |
|---|---|---|
| `GET /eval/recipes` | `GET /recipes` | analytics' response |
| `GET /eval/runs?recipe=recipe-a` | `GET /runs?recipe=recipe-a` | analytics' response |
| `POST /eval/runs` body `{"recipe":"recipe-a"}` | `POST /runs` same body | analytics' `202` |
| `GET /eval/runs/7/questions` | `GET /runs/7/questions` | analytics' response |
| `POST /eval/runs/9/cancel` | `POST /runs/9/cancel` | analytics' `200` or `409` |
| `GET /eval/compare?a=7&b=8` | `GET /compare?a=7&b=8` | analytics' `200`, `404`, `409` or `422` |

Center's own responses (D1):

```http
HTTP/1.1 503 Service Unavailable
Content-Type: application/json
Cache-Control: no-store

{"detail": "evaluation service unavailable"}
```

| Condition | Status | `detail` |
|---|---|---|
| Connection refused, DNS failure, dial error, reset before a response | `503` | `evaluation service unavailable` |
| `[go.analytics].url` empty | `503` | `evaluation service not configured` |
| No response headers within `[go.analytics].timeout` | `504` | `evaluation service timed out` |
| Client disconnected | none written | (debug log only) |

Field naming: `detail` is the key analytics already uses. JSON stays snake_case.

Config (TOML):

```toml
[go.analytics]
url="http://127.0.0.1:8090"   # empty = not configured: /eval/* answers 503
timeout="15s"                  # wait for analytics' response headers; then 504
```

## UI Changes

None in this feature. The SPA's handling of `503`/`504` (the "Evaluation service unavailable" and "Can't refresh" states) is #3 and #4, specified in design §3.3. A7 only adds the dev-server proxy entry.

## Edge Cases

1. **Analytics down at center start, up later.** Each request dials fresh, so the first request after analytics starts succeeds without a center restart (P10, L2).
2. **Analytics restarts mid-response** (after headers). The status is already sent, so the body is truncated and ReverseProxy logs it. The SPA sees a failed JSON parse and treats it as a network error (#3). No special handling.
3. **Client aborts** (tab closed, SPA poll cancelled). The upstream request is cancelled with the request context, nothing is written, and the abort is logged at debug, not warn, so polling doesn't flood the logs (P9).
4. **Analytics returns its own `503` or `500`.** It is passed through unchanged with analytics' JSON `detail`. The SPA can't tell it from center's `503`, which is fine: both mean "can't serve eval now".
5. **Slow `/recipes`.** Analytics probes every recipe concurrently. A dead recipe host makes the probe wait for its own gRPC deadline. Checked 2026-12-30: the probe is one `IndexStatus` call with `index_status_deadline_s` = 5 (`deploy/analytics.compose.toml`), no retries, recipes in parallel, so `/recipes` takes at most about 5 s. `timeout` = 15 s leaves 3× headroom. If `index_status_deadline_s` is raised above about 12 s, raise `[go.analytics].timeout` with it.
6. **Encoded path segments** (`/eval/runs/7%2F8`). `RawPath` is preserved, and analytics decides (it returns `404` or `422`) (P11).
7. **Bare `/eval` or `/evaluation`.** Not proxied. They fall to the static handler (`GET`: 404 or index, other methods: 405) (R1).
8. **Unknown methods** (`DELETE /eval/runs/7`). Forwarded. Analytics answers `405` (P4).
9. **Misconfigured URL** (`analytics:8090` with no scheme, `ftp://…`, a URL with a query). Center refuses to start with a validation message (C3) instead of returning `503` forever.
10. **Dial hangs** (blackholed host). The dial's own timeout fires (default transport, about 30 s). That is a dial error, so `503`, not `504`. It is slower than `timeout`, but correctly classified (P8). Acceptable for a lab stack.

## Testing Criteria

Test cases for owner approval (PRD section 0.4) before any test code is written. Go unit tests use `httptest.Server` as the fake analytics.

### Proxy (P, `internal/evalproxy`)

- **P1.** `GET /eval/recipes` reaches the upstream as `GET /recipes`. The upstream's status, `Content-Type` and body come back byte for byte.
- **P2.** `POST /eval/runs` with a JSON body reaches the upstream with the same method, `Content-Type` and body. The upstream's `202` and body come back.
- **P3.** The query is preserved: `/eval/compare?a=7&b=8` → upstream `RawQuery == "a=7&b=8"`.
- **P4.** Upstream `404`, `409`, `422`, `500`, `503` and `405` pass through with their bodies unchanged (table test).
- **P5.** Upstream unreachable (a listener opened, then closed) → `503`, `Content-Type: application/json`, `Cache-Control: no-store`, body `{"detail":"evaluation service unavailable"}`.
- **P6.** Empty `url` → `503` `{"detail":"evaluation service not configured"}`, and no connection attempt (the handler is built without a transport, or the fake dialer counts zero calls).
- **P7.** The upstream sleeps longer than `timeout` (set to 50 ms in the test) before writing headers → `504` `{"detail":"evaluation service timed out"}`.
- **P8.** Classification unit test: a synthetic `*net.OpError{Op: "dial"}` with `Timeout() == true` maps to `503`, not `504`. A DNS error maps to `503`.
- **P9.** The client cancels the request context while the upstream is waiting → the handler returns, writes no status, and the upstream request's context is cancelled. No warn log.
- **P10.** One handler instance: a request while the upstream port is closed gives `503`. Start a server on that port, and the next request gives `200`.
- **P11.** Prefix stripping: `/eval/runs/7/questions` → upstream path `/runs/7/questions`; `/eval/runs/7%2F8` → upstream `RawPath` `/runs/7%2F8`.
- **P12.** `X-Forwarded-For` and `X-Forwarded-Proto` are set on the upstream request.

### Router (R, `internal/httpapi`)

- **R1.** With `Eval` set: `/eval/recipes` reaches the eval handler. `POST /upload`, `/upload/{id}`, `POST /ask`, `GET /documents` and `/` (static) still reach their own handlers. A bare `/eval` reaches the static handler, not the eval handler.
- **R2.** With `Eval` set and `Static` nil, `/eval/x` is still proxied. With `Eval` nil (never in production, `main` always builds it), `/eval/x` gives `404`.

### Config (C, `internal/config`)

- **C1.** `[go.analytics] url="http://127.0.0.1:8090" timeout="15s"` decodes into `Go.Analytics.URL` and `Go.Analytics.Timeout` (15 s).
- **C2.** An empty or absent `url` validates, with or without `timeout`.
- **C3.** Rejected `url` values, each with its own message: `analytics:8090` (no scheme), `ftp://h:1`, `http://` (no host), `http://u:p@h:1`, `http://h:1/?x=1`, `http://h:1/#f`, `http://h:1/api`.
- **C4.** `url` set with `timeout` absent, `"0s"` or negative → rejected: `go.analytics.timeout must be > 0 when go.analytics.url is set`.
- **C5.** Every shipped center config (`config.toml`, `deploy/config.compose.toml`, `deploy/config.e2e.toml`, `deploy/config.faults*.toml`) loads and has the A6 values. This extends the existing shipped-config test if one exists, or adds one.

### Wiring (W, `cmd`)

- **W1.** `main`'s router build passes a non-nil `Eval` handler built from config (extend the existing server test: `GET /eval/recipes` against a config with an empty `url` returns `503` "not configured").

### E2E (E, `services/center/e2e`, `make e2e`)

- **E1.** On the e2e stack (analytics never started, `url="http://analytics:8090"`): `GET /eval/recipes` → `503` with JSON `detail` `evaluation service unavailable`. In the same test, `GET /documents` → `200`. This covers PRD section 10 "Analytics service down … the rest of the app is unaffected."

### Live acceptance (L, manual, results in the plan's build notes)

- **L1.** `make stack`: `curl -s :8080/eval/recipes` equals `curl -s :8090/recipes` (status 200; bodies equal apart from probe timing). `curl -s :8080/eval/healthz` → `{"status":"ok"}`.
- **L2.** `docker compose stop analytics`: `:8080/eval/recipes` → `503` JSON, `:8080/documents` → `200`, and the UI at `:8080` loads and Ask works. `docker compose start analytics`: `:8080/eval/recipes` → `200` with no center restart.

## Dependencies

- Analytics API from epic `rag-eval-retrieval-e2e` #8 (`services/analytics/src/analytics/api/app.py`), and its compose service `analytics` on `8090` (#9).
- Center router `services/center/internal/httpapi/routes.go`, config `services/center/internal/config/config.go`, main wiring in `services/center/cmd/`.
- No dependency on #0 or #2. #3 depends on this feature.
- Branch `feature/eval-proxy` from `rag_eval`, merged back into `rag_eval` (trunk).
