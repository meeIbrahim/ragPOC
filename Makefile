.PHONY: grpc-generate proto-check run_migrations run_worker run_server run_analytics reset_index eval test test-analytics test-integration e2e e2e-faults web-acceptance up stack stack-b down demo demo-reset go_migrate go_migrate_down

# Compose project of this checkout: compose's own default (the folder name, normalized), set
# explicitly so `make down` always matches what `make stack` started, and demo-reset only ever
# touches this checkout's volumes and data folders. The e2e scripts pass their own -p.
COMPOSE_PROJECT_NAME ?= $(shell basename "$(CURDIR)" | tr 'A-Z' 'a-z' | tr -cd 'a-z0-9_-' | sed 's/^[^a-z0-9]*//')
export COMPOSE_PROJECT_NAME

# gRPC
# Go stubs: buf and both protoc plugins are pinned in services/center/tools/go.mod (a separate
# module, so the service image never downloads them) and run through `go tool`.
# The proto's own directory is the include root: with -I./protos, protoc writes
# `from rag.v1 import rag_pb2`, which resolves to this service's `rag` package and fails. The
# sed turns the bare `import rag_pb2` into an import from the `generated` package.
grpc-generate:
	cd services/rag-service && uv run python -m grpc_tools.protoc \
		-I../../protos/rag/v1 \
		--python_out=src/generated \
		--pyi_out=src/generated \
		--grpc_python_out=src/generated \
		../../protos/rag/v1/rag.proto
	sed -i.bak 's/^import rag_pb2 as rag__pb2$$/from generated import rag_pb2 as rag__pb2/' \
		services/rag-service/src/generated/rag_pb2_grpc.py
	rm services/rag-service/src/generated/rag_pb2_grpc.py.bak
	# The same stubs for analytics (epic 3 #2, D3): a subpackage, because the analytics dev venv also
	# installs rag-service and its top-level `generated` package. protoc runs from the rag-service
	# env, which has grpcio-tools; analytics needs only grpcio and protobuf at runtime.
	cd services/rag-service && uv run python -m grpc_tools.protoc \
		-I../../protos/rag/v1 \
		--python_out=../analytics/src/analytics/generated \
		--pyi_out=../analytics/src/analytics/generated \
		--grpc_python_out=../analytics/src/analytics/generated \
		../../protos/rag/v1/rag.proto
	sed -i.bak 's/^import rag_pb2 as rag__pb2$$/from analytics.generated import rag_pb2 as rag__pb2/' \
		services/analytics/src/analytics/generated/rag_pb2_grpc.py
	rm services/analytics/src/analytics/generated/rag_pb2_grpc.py.bak
	cd services/center/tools && go tool buf generate ../../../protos --template ../../../protos/buf.gen.yaml

# Lint plus a backward-compatibility check of protos/ against the local PROTO_BASE branch (a branch
# name: buf reads it as branch=; keep it current with `git fetch origin main:main`), so a
# renumbered or retyped field fails `make test` before a running center or analytics reads it
# wrong. The git common dir is the main repo's .git even from a linked worktree, where .git is a
# file buf can't read.
PROTO_BASE ?= main
proto-check:
	@git rev-parse --verify -q "refs/heads/$(PROTO_BASE)" >/dev/null || { echo "proto-check: no local '$(PROTO_BASE)' branch; run: git fetch origin $(PROTO_BASE):$(PROTO_BASE)" >&2; exit 1; }
	cd services/center/tools && go tool buf lint ../../../protos
	cd services/center/tools && go tool buf breaking ../../../protos \
		--against "$$(git rev-parse --path-format=absolute --git-common-dir)#branch=$(PROTO_BASE),subdir=protos"

# Needs Qdrant (`make up`); needs no Ollama and leaves the stack running. MinIO buckets are
# created by `make go_migrate`.
run_migrations:
	cd services/rag-service && uv run python -m migration.main

# The real ingest consumer (needs Ollama with [rag].embedding_model pulled). For the Phase 0 stub:
# `make run_worker ARGS="--mode indexed"`.
run_worker:
	cd services/rag-service && uv run python -m rag.consumer $(ARGS)

# The gRPC query server on [rag_grpc].port; needs GROQ_API_KEY in the environment.
run_server:
	cd services/rag-service && uv run python -m rag.server $(ARGS)

# The eval analytics service on the host (epic 3 #9): the #8 HTTP API on 127.0.0.1:8090 with
# services/analytics/analytics.toml (localhost MinIO, Redis and recipe A). The MinIO credentials
# default to the local development values compose gives MinIO; values set in the shell win. Not
# next to `make stack`: its analytics container binds the same port.
run_analytics:
	cd services/analytics && \
		ANALYTICS_MINIO_ACCESS_KEY="$${ANALYTICS_MINIO_ACCESS_KEY:-minio_user}" \
		ANALYTICS_MINIO_SECRET_KEY="$${ANALYTICS_MINIO_SECRET_KEY:-minio_password}" \
		uv run analytics serve $(ARGS)

# Deletes one namespace's points and indexed_documents rows (dev only). ARGS must carry
# --namespace {user,eval}; dry run unless it also has --yes:
#   make reset_index ARGS="--namespace eval --yes"
reset_index:
	cd services/rag-service && uv run python -m rag.tools.reset_index $(ARGS)

# Retrieval eval: ingests evals/corpus into the `eval` namespace (needs run_worker) and reports
# hit@k; never writes to `user`; no Groq calls.
eval:
	cd services/rag-service && uv run python ../../evals/run_eval.py $(ARGS)

# The web suite reinstalls only when the lockfile is newer than the last install; the build is
# the type check.
test: proto-check
	cd services/center && go test -race ./...
	cd services/rag-service && uv run pytest
	$(MAKE) test-analytics
	cd services/web && { { [ -f node_modules/.package-lock.json ] && [ ! package-lock.json -nt node_modules/.package-lock.json ]; } || npm ci --ignore-scripts; } && npm test && npm run build

# Golden-set tools (services/analytics); no infra. Part of `make test`.
test-analytics:
	cd services/analytics && uv run pytest

# Tests against the dev infra (`make up`: Redis and Qdrant on localhost; `make run_server` for
# the rag.server test, which makes no Groq call). Each test skips when its service is not
# configured or not reachable. The MinIO test runs against a throwaway MinIO with one-run random
# credentials (scripts/with-throwaway-minio.sh, needs Docker), or against yours if MINIO_URL,
# MINIO_ACCESS_KEY and MINIO_SECRET_KEY are already set.
REDIS_ADDR ?= localhost:6379
REDIS_URL ?= redis://localhost:6379/0
QDRANT_URL ?= http://localhost:6333
RAG_GRPC_ADDR ?= localhost:50051
test-integration:
	cd services/center && REDIS_ADDR=$(REDIS_ADDR) go test -race -count=1 -tags integration ./internal/events/redis/
	cd services/center && RAG_GRPC_ADDR=$(RAG_GRPC_ADDR) go test -race -count=1 -tags integration ./internal/ragclient/
	cd services/rag-service && REDIS_URL=$(REDIS_URL) QDRANT_URL=$(QDRANT_URL) \
		../../scripts/with-throwaway-minio.sh uv run pytest -m integration -rs
	cd services/analytics && REDIS_URL=$(REDIS_URL) ../../scripts/with-throwaway-minio.sh uv run pytest -m integration -rs

# Compose e2e of the whole system in an isolated project (needs Docker, takes a few minutes).
# `make e2e SCENARIOS="crash hang"` runs only those scenarios.
e2e:
	./scripts/e2e.sh $(SCENARIOS)

# Failure-injection e2e (Redis outages, killed workers, concurrent duplicates). Separate from
# `make e2e` so a timing flake here never turns the stable run red.
# `make e2e-faults SCENARIOS=redis_outage_short` runs only that one.
e2e-faults:
	./scripts/e2e.sh --faults $(SCENARIOS)

# Slice 1d UI acceptance in a real browser (Playwright) against the running `make stack-b`
# (start it first: GROQ_API_KEY="$$GROQ" make stack-b). Installs the pinned chromium, then runs
# e2e/slice-1d.spec.ts; it stops and restarts this project's analytics container at the end.
# Not part of `make test`.
web-acceptance:
	@echo "compose project: $(COMPOSE_PROJECT_NAME)"
	cd services/web && npx playwright install chromium && COMPOSE_PROJECT_NAME="$(COMPOSE_PROJECT_NAME)" npm run test:e2e

go_migrate:
	go build -C services/center -o ../../bin/migrate ./migrations
	./bin/migrate -config=config.toml

go_migrate_down:
	go build -C services/center -o ../../bin/migrate ./migrations
	./bin/migrate -config=config.toml -down

# Infrastructure only (MinIO, Qdrant, Redis): the host dev loop runs the API and the worker itself.
up:
	@echo "compose project: $(COMPOSE_PROJECT_NAME)"
	docker compose up -d

# The whole system in containers. GIT_SHA (short sha, -dirty when the tree has changes, untracked
# files included) is baked into the analytics image and recorded on every run (Decision 11); it is
# set on this target only, so no other target runs git. A GIT_SHA from the shell wins.
stack: GIT_SHA ?= $(shell git rev-parse --short HEAD 2>/dev/null || echo unknown)$(shell [ -n "$$(git status --porcelain 2>/dev/null)" ] && echo -dirty)
stack:
	@echo "compose project: $(COMPOSE_PROJECT_NAME), analytics sha: $(GIT_SHA)"
	GIT_SHA="$(GIT_SHA)" docker compose --profile app up -d --build

# The whole system plus recipe B (epic 3 #10): eval-only, 500/75 chunking, gRPC on 127.0.0.1:50052.
# Opt-in; `make stack` alone starts recipe A only. Run `make down` first to go back to an A-only stack.
stack-b: GIT_SHA ?= $(shell git rev-parse --short HEAD 2>/dev/null || echo unknown)$(shell [ -n "$$(git status --porcelain 2>/dev/null)" ] && echo -dirty)
stack-b:
	@echo "compose project: $(COMPOSE_PROJECT_NAME), analytics sha: $(GIT_SHA), with recipe B"
	GIT_SHA="$(GIT_SHA)" docker compose --profile app --profile recipe-b up -d --build

# Always includes recipe B, so it never outlives the stack.
down:
	@echo "compose project: $(COMPOSE_PROJECT_NAME)"
	docker compose --profile app --profile recipe-b down

# Scripted demo against the running stack (start it with GROQ_API_KEY="$$GROQ" make stack).
demo:
	bash scripts/demo.sh

# Deletes this checkout's stack data (volumes and data folders) after a typed "reset".
demo-reset:
	bash scripts/demo-reset.sh
