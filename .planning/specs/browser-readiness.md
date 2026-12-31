# Spec: browser-readiness

**Created**: 2026-11-16
**Status**: done (merge a6e1f68)
**Author**: Muhammad Ibrahim
**Epic**: phase-3-query-and-ui (feature 5)
**Size**: S

---

## Problem

A browser can't use the system in compose yet, for three reasons:
1. Go serves no web page.
2. `POST /upload` returns a presigned PUT URL signed for `minio:9000`. That compose service name doesn't resolve from the host, and the host is part of the signature, so the URL can't simply be rewritten.
3. The browser PUT from `http://localhost:8080` to MinIO at `http://localhost:9000` is cross-origin, and nothing pins MinIO's CORS to the UI.

The epic calls the presign host the most likely demo breaker.

## Goal

With compose up:
- `curl -X PUT --data-binary @file "<upload_url>"` from the host succeeds with a URL from `POST /upload`.
- A CORS preflight from `Origin: http://localhost:8080` is allowed by MinIO.
- `GET /` serves `index.html` from `[go.ui].static_dir` when it is set.

`make e2e` and `make e2e-faults` still pass. Their in-network PUT keeps working through a `minio:9000` public URL.

## User Stories

- As a demo presenter, I open `http://localhost:8080`, pick a file, and the upload goes straight from my browser to MinIO without CORS or DNS errors.
- As a developer, I run the Go service and its tests without Node installed or a UI built.

---

## Decisions (spec session 2026-11-16)

| # | Decision | Choice |
|---|---|---|
| D1 | Source of the built SPA | A directory from new key `[go.ui].static_dir`. Empty means no UI is served. Feature 8 copies the Vite build into the image and sets it; in dev it can point at the build output. No `go:embed`, so the Go build and tests never need Node. |
| D2 | MinIO CORS | Pin `MINIO_API_CORS_ALLOW_ORIGIN=http://localhost:8080` on the compose `minio` service, and prove it with a preflight check. The e2e override needs none (no browser). |

Agent defaults (owner may veto):

| # | Default | Reason |
|---|---|---|
| A1 | `[minio].public_url` is required in Go: a full URL with an `http` or `https` scheme, a non-empty host and an optional port; the path is empty or `/`; no query, fragment or userinfo. Startup validation rejects anything else (amended at gate review, 2026-11-16). | It must be valid wherever presigning runs; fail fast instead of handing out broken URLs. |
| A2 | A second minio-go client, built from `public_url` with the same credentials and an explicit `Region` (MinIO's default `us-east-1`, a named constant), is used **only** by `PresignedUploadURL`. Every other call keeps the `[minio].url` client. | Presigning is local signing, but without `Region` minio-go makes a network call to find the bucket location, which fails because `localhost` from inside the container is not MinIO. |
| A3 | `public_url` values: `config.toml` (host dev) `http://localhost:9000`; `deploy/config.compose.toml` `http://localhost:9000`; `deploy/config.{e2e,faults,faults-blackhole}.toml` `http://minio:9000`. | The e2e test PUTs from inside the compose network. |
| A4 | `static_dir` is optional: absent or `""` means no UI (amended at gate review, 2026-11-16: a plain string can't tell a missing key from `""`). When set, it must be an existing directory containing `index.html`, or startup fails. The value is `""` in every config file for now; feature 8 sets the compose one. | Fail fast; this feature ships no UI build. |
| A5 | Static handler mounted at `/` (no method), returning 405 with `Allow: GET, HEAD` for other methods. `GET /` overlaps `/upload/` and makes `ServeMux` panic (owner-accepted deviation, 2026-11-16). More specific patterns (`POST /upload`, `/upload/`, `POST /ask`, `GET /documents`) still win. No SPA fallback: unknown paths are 404 (single screen, no client-side routing). | Few moving parts. |
| A6 | Directory listings are off: a directory request without `index.html` is 404, never a file listing. Path segments starting with `.` are 404 (amended at gate review, 2026-11-16). | Don't expose the file tree. |
| A7 | `index.html` is sent with `Cache-Control: no-cache`; other files use `http.FileServer` defaults. | A rebuilt UI shows after a reload without stale HTML. Long caching for hashed assets is a later tweak. |
| A8 | Python `config_reader` models `[minio].public_url` (read, unused) so it is not reported as unknown. | Same treatment as `rag_grpc.host`. |
| A9 | Edits to `docker-compose.yml` and `deploy/*.toml` need the owner's approval (they hold credentials): show hunks only. | Standing rule for this repo. |

---

## Requirements

### Must Have

1. Config, Go: `MinioConfig.PublicURL` (`toml:"public_url"`) with validation per A1; `GoConfig.UI.StaticDir` (`[go.ui].static_dir`) with validation per A4.
2. Config files updated per A3 and A4 (`config.toml` plus the four `deploy/*.toml`).
3. `internal/storage/minio`: the presign client per A2. `minio.New` builds both clients; the presign client never dials at startup.
4. `docker-compose.yml`: `MINIO_API_CORS_ALLOW_ORIGIN=http://localhost:8080` on `minio` (D2).
5. Static serving: a handler per A5 to A7, mounted in `internal/httpapi/routes.go` only when `static_dir` is non-empty.
6. Python: `[minio].public_url` modelled per A8, with a unit test that it is not in `unknown_keys`.
7. Tests and acceptance checks listed under Testing Criteria.

### Nice to Have

- Long-lived `Cache-Control` for Vite's hashed `/assets/*` files.

### Out of Scope

- Building or bundling the SPA, and setting `static_dir` in compose (feature 8).
- Any UI code (feature 7).
- CORS on Go: same origin, so none (L20).
- HTTPS, auth, or MinIO bucket policies.
- Changing the upload flow (bytes still go browser to MinIO by presigned PUT).
- Presigned GET for the ingestion bucket (`PresignedIngestionURL`, unused; B7).
- PRD edits beyond a one-line 4.5 note for `[go.ui].static_dir`, made only with the owner's approval.

---

## Data Model

None.

## API Changes

- `POST /upload`: same request and response shape. `upload_url` now uses `public_url`'s scheme and host. Compose example: `"upload_url": "http://localhost:9000/<upload_bucket>/<object>?X-Amz-Algorithm=...&X-Amz-Signature=..."`.
- `GET /` and static files: new when `static_dir` is set (`200 text/html` for `/`, file types by extension, `404` for missing files and for directories).

Config, added to PRD 4.5 shapes:

```toml
[minio]
public_url="http://localhost:9000"   # signs presigned PUT URLs only

[go.ui]
static_dir=""                         # built SPA directory; empty = no UI
```

## UI Changes

None in this feature.

---

## Edge Cases

1. **e2e inside compose.** The test container PUTs to the presigned URL, so the e2e configs use `http://minio:9000` (A3). The existing `make e2e` upload checks prove it.
2. **Host dev run.** `url` and `public_url` both point at `localhost:9000`, and the second client signs the same host.
3. **`public_url` unreachable from Go.** Startup and presigning must not need it (A2). A test signs with an unroutable host and checks there is no error and no delay.
4. **Bad `public_url`** (missing scheme, has a path, `ftp://`): startup fails with a clear message.
5. **`static_dir` set but missing, or without `index.html`:** startup fails with a clear message.
6. **Route overlap:** `GET /documents`, `POST /ask` and `/upload/...` still reach their handlers with the static handler mounted. `GET /ask` and `GET /upload` become 404 from the static handler instead of the mux's 405 (deviation, A5); with no `static_dir`, behaviour is unchanged.
7. **Path traversal** (`GET /../config.toml`, encoded variants): never returns bytes from outside `static_dir`. `ServeMux` may answer unclean paths with a 301 to the cleaned path; the target stays inside the site (covered by a test).
8. **Directory request without `index.html`:** 404, no listing (A6).
9. **Preflight from another origin:** MinIO omits `Access-Control-Allow-Origin`, so the browser blocks it. That's expected (D2).
10. **Presigned URL expiry:** unchanged; an expired URL gives MinIO's 403 as today.

## Testing Criteria

### Go unit
- Config: `public_url` valid and invalid cases (A1); `static_dir` empty, missing directory, directory without `index.html`, valid (A4).
- Storage: a client built with `public_url=http://localhost:9000` and `url=minio:9000` returns an `upload_url` with host `localhost:9000`. With `public_url` set to an unroutable address, presigning returns at once without error (no network call).
- Static handler (`t.TempDir`, `httptest`): `/` serves `index.html` with `Cache-Control: no-cache`; an asset is served; a missing file is 404; a directory is 404 with no listing; a dotfile is 404; `POST` is 405 with `Allow: GET, HEAD`; traversal attempts never return a file outside the directory (a 301 to a cleaned in-site path is fine).
- Router: with static mounted, the existing routes and methods still behave (`GET /documents` 200, `POST /ask` reaches its handler, `/upload/{id}` unaffected, no registration panic).

### Python unit
- `[minio].public_url` is parsed and not in `unknown_keys`.

### Acceptance against compose (manual runbook steps, recorded in the plan build notes)
- `POST /upload` from the host, then `curl -X PUT --data-binary @evals/corpus/kubernetes-pods.md "<upload_url>"` gives 200. Confirm, then poll to `INDEXED`.
- `curl -i -X OPTIONS -H "Origin: http://localhost:8080" -H "Access-Control-Request-Method: PUT" "<upload_url>"` returns `Access-Control-Allow-Origin: http://localhost:8080`. The same with `Origin: http://evil.example` does not.
- With `static_dir` pointed at a temp directory holding an `index.html`, `curl -i http://localhost:8080/` returns it (temporary override, not committed).

### Regression
- `make test`, `make e2e` and `make e2e-faults` pass.

## Dependencies

- `main` at `55797cb`. Feature 3's `GET /documents` route exists when the router test runs, if built first in the shared plan.
- Feature 7 (Web UI) and feature 8 (Compose and demo) consume this.
- Verify `MINIO_API_CORS_ALLOW_ORIGIN` against the pinned MinIO release (`RELEASE.2025-09-07T16-13-09Z`) during the build; the preflight check is the proof.

## Notes

- The PRD 4.5 `[minio].public_url` key and its comment already exist in rev 3.
- Plan idea: features 2, 3 and 5 share one plan and one PR.
