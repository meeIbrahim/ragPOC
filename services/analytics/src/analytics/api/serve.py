"""`analytics serve` (epic 3 #8, spec A13, plan PD11).

Everything that can refuse to start (config, MinIO credentials, schema, eval paths) is checked here,
before uvicorn binds the port; the lifespan then re-scores and starts the executor (Decision 20).
One process and one worker: SQLite has one writer (S19).
"""

from __future__ import annotations

import functools
import logging
import sqlite3
import sys
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any

import uvicorn

import analytics
from analytics.api.app import ApiDeps, create_app
from analytics.api.service import rescore_on_start
from analytics.api.sha import resolve_analytics_sha
from analytics.config import load_config, load_minio_credentials
from analytics.errors import EXIT_OK, EXIT_USAGE, SetupError
from analytics.executor import EvalPaths, ProductionStages, RunExecutor
from analytics.recipe_client import clients_from_config
from analytics.store import SchemaTooNew, Store

logger = logging.getLogger(__name__)


def serve(
    config_path: Path,
    *,
    environ: Mapping[str, str],
    cwd: Path,
    uvicorn_run: Callable[..., Any] = uvicorn.run,
) -> int:
    logging.basicConfig(
        level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s"
    )
    try:
        config = load_config(config_path)
        credentials = load_minio_credentials(environ)
        paths = EvalPaths.discover(cwd)
        analytics_sha = resolve_analytics_sha(
            environ, Path(analytics.__file__).resolve().parent
        )
        store = Store(config.store.path)
        store.migrate()
    except (SetupError, SchemaTooNew) as error:
        print(error, file=sys.stderr)
        return EXIT_USAGE
    except (
        sqlite3.Error,
        OSError,
    ) as error:  # e.g. an unwritable or blocked store folder
        print(f"store {config.store.path}: {error}", file=sys.stderr)
        return EXIT_USAGE

    executor = RunExecutor(
        store,
        config,
        paths,
        ProductionStages(store, config, paths.corpus, credentials=credentials),
    )
    deps = ApiDeps(
        store=store,
        config=config,
        paths=paths,
        executor=executor,
        analytics_sha=analytics_sha,
        open_probers=clients_from_config,
        rescore=functools.partial(
            rescore_on_start, store, paths.golden, config.matcher.tau
        ),
    )
    logger.info(
        "analytics %s: store %s, serving on %s:%d",
        analytics_sha,
        config.store.path,
        config.api.host,
        config.api.port,
    )
    # The app object (not an import string) also rules out more than one worker.
    uvicorn_run(
        create_app(deps),
        host=config.api.host,
        port=config.api.port,
        workers=1,
        reload=False,
        log_level="info",
    )
    return EXIT_OK
