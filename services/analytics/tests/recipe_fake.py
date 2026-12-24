"""An in-process RagEngineService for the recipe client tests (spec A8, plan PD3).

A plain module, not a conftest: a sub-conftest would shadow the top-level `conftest` that other
tests import by name. Each test sets `servicer.behaviour` per method to a response, a gRPC status
to abort with, an exception to raise, or a sleep before answering. The collect tests (#5, plan PD2)
also need an answer per call: a Script plays its steps in order, and a callable answers per request.
"""

from __future__ import annotations

import socket
import threading
import time
from concurrent import futures
from dataclasses import dataclass, field
from typing import Any

import grpc

from analytics.generated import rag_pb2, rag_pb2_grpc


@dataclass
class Abort:
    code: grpc.StatusCode
    details: str


@dataclass
class Sleep:
    seconds: float
    then: Any = None  # the response sent after sleeping, if the client is still waiting


class Script:
    """Each call takes the next step; the last step repeats. A step is any other behaviour."""

    def __init__(self, steps: list[Any]) -> None:
        if not steps:
            raise ValueError("a script needs at least one step")
        self._steps = list(steps)
        self._lock = threading.Lock()  # the server answers on a thread pool

    def next(self) -> Any:
        with self._lock:
            return self._steps.pop(0) if len(self._steps) > 1 else self._steps[0]


class FakeServicer(rag_pb2_grpc.RagEngineServiceServicer):
    def __init__(self) -> None:
        self.requests: dict[str, list[Any]] = {"IndexStatus": [], "Retrieve": []}
        self.behaviour: dict[str, Any] = {
            "IndexStatus": rag_pb2.IndexStatusResponse(fingerprint="fp-a"),
            "Retrieve": rag_pb2.RetrieveResponse(),
        }

    def _answer(self, method: str, request: Any, context: grpc.ServicerContext) -> Any:
        self.requests[method].append(request)
        behaviour = self.behaviour[method]
        if isinstance(behaviour, Script):
            behaviour = behaviour.next()
        if callable(behaviour):  # exception instances are not callable, so they fall through
            behaviour = behaviour(request)
        if isinstance(behaviour, Sleep):
            time.sleep(behaviour.seconds)
            return behaviour.then
        if isinstance(behaviour, Abort):
            context.abort(behaviour.code, behaviour.details)
        if isinstance(behaviour, BaseException):
            raise behaviour
        return behaviour

    def IndexStatus(self, request, context):  # noqa: N802 (gRPC method name)
        return self._answer("IndexStatus", request, context)

    def Retrieve(self, request, context):  # noqa: N802 (gRPC method name)
        return self._answer("Retrieve", request, context)


@dataclass
class FakeRecipe:
    servicer: FakeServicer = field(default_factory=FakeServicer)
    port: int = 0
    _server: grpc.Server | None = None
    _executor: futures.ThreadPoolExecutor | None = None

    def start(self) -> FakeRecipe:
        executor = futures.ThreadPoolExecutor(max_workers=4)
        server = grpc.server(executor)
        rag_pb2_grpc.add_RagEngineServiceServicer_to_server(self.servicer, server)
        bound = server.add_insecure_port(f"127.0.0.1:{self.port}")
        if bound == 0:
            executor.shutdown(wait=False)
            raise RuntimeError(f"cannot bind 127.0.0.1:{self.port}")
        self.port = bound
        server.start()
        self._server, self._executor = server, executor
        return self

    def stop(self) -> None:
        if self._server is not None:
            self._server.stop(None)
            self._server = None
        if self._executor is not None:
            self._executor.shutdown(wait=False)
            self._executor = None

    def restart(self, bind_budget_s: float = 2.0) -> None:
        """Stops, then serves again on the same port (plan PD5); retries the bind briefly."""
        self.stop()
        deadline = time.monotonic() + bind_budget_s
        while True:
            try:
                self.start()
                return
            except RuntimeError:
                if time.monotonic() >= deadline:
                    raise
                time.sleep(0.05)

    @property
    def target(self) -> str:
        return f"127.0.0.1:{self.port}"


def free_port() -> int:
    """A port with nothing listening (plan PD4); the reuse race is negligible on a laptop."""
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]
