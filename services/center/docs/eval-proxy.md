# `/eval/*` proxy to analytics

Center forwards every `/eval/<path>?<query>` to the analytics API as `/<path>?<query>`, so the web UI reaches analytics on center's own origin with no CORS (PRD S12, spec `.planning/specs/eval-proxy.md`). Method, headers and body go through unchanged, and so does analytics' response, including its own errors. Code: `internal/evalproxy`, mounted at `/eval/` in `internal/httpapi/routes.go`.

## Routes

| Center | Analytics |
|---|---|
| `GET /eval/recipes` | `GET /recipes` |
| `GET /eval/runs?recipe=<name>` | `GET /runs?recipe=<name>` |
| `POST /eval/runs` | `POST /runs` |
| `GET /eval/runs/<id>` | `GET /runs/<id>` |
| `GET /eval/runs/<id>/questions` | `GET /runs/<id>/questions` |
| `POST /eval/runs/<id>/cancel` | `POST /runs/<id>/cancel` |
| `GET /eval/compare?a=<id>&b=<id>` | `GET /compare?a=<id>&b=<id>` |
| `GET /eval/healthz` | `GET /healthz` |

Any other `/eval/...` path is forwarded too, and analytics answers it (usually `404` or `405`). A bare `/eval` is not proxied: it gets the static UI handler's answer, or `404` when no UI is served.

## Center's own answers

All are JSON in analytics' error shape, with `Content-Type: application/json` and `Cache-Control: no-store`:

| Condition | Status | Body |
|---|---|---|
| Analytics unreachable (refused, DNS failure, dial error or timeout, reset before a response) | `503` | `{"detail":"evaluation service unavailable"}` |
| `[go.analytics].url` is empty | `503` | `{"detail":"evaluation service not configured"}` |
| No response headers within `[go.analytics].timeout` | `504` | `{"detail":"evaluation service timed out"}` |
| The client went away | nothing written | debug log only |

Each `503` or `504` from a failed upstream call logs one `WARN eval proxy` line with the method, path, class (`unavailable` or `timeout`) and error. The "not configured" `503` logs nothing per request; center logs it once at startup. If analytics fails after its headers are sent, the response is already `200`: center aborts the client connection (the body is cut off) and the proxy's error log records it at warn. No retries: every request dials fresh, so analytics can stop and start without a center restart. Upload, documents, Ask and the UI don't depend on analytics.

A blackholed analytics host fails after the transport's dial timeout (about 30 s), as a `503`, not after `timeout`.

## Config

```toml
[go.analytics]
url="http://127.0.0.1:8090"   # empty = not configured: /eval/* answers 503
timeout="15s"                  # wait for analytics' response headers; then 504
```

| File | `url` |
|---|---|
| `config.toml` (host, `make run_analytics`) | `http://127.0.0.1:8090` |
| `deploy/config.compose.toml` | `http://analytics:8090` |
| `deploy/config.e2e.toml` | `http://analytics:8090` (the e2e stack never starts analytics, so the `eval_proxy_down` subtest sees a `503`) |
| `deploy/config.faults*.toml` | empty |

`url` must be an absolute `http` or `https` URL with a host and no credentials, path, query or fragment. When it is set, `timeout` must be > 0. Analytics' `/recipes` probe takes up to `index_status_deadline_s` (5 s); if that goes above about 12 s, raise `timeout` with it.

The Vite dev server (`npm run dev`) proxies `/eval` to center as well.

## Manual check

With `make stack` up:

```sh
curl -s localhost:8080/eval/healthz                       # {"status":"ok"}
diff <(curl -s localhost:8080/eval/recipes | jq -S .) <(curl -s localhost:8090/recipes | jq -S .) && echo same
                                                          # can differ only if a recipe's probe flips between the calls
docker compose stop analytics
curl -s -w ' %{http_code}\n' localhost:8080/eval/recipes  # {"detail":"evaluation service unavailable"} 503
curl -s -o /dev/null -w '%{http_code}\n' localhost:8080/documents   # 200
docker compose start analytics
curl -s -o /dev/null -w '%{http_code}\n' localhost:8080/eval/recipes # 200, no center restart
```
