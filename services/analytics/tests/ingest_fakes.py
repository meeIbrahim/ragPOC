"""In-memory MinIO and Redis stand-ins for the ingest driver tests (epic 3 #3, plan PD4).

A plain module, not a conftest: a sub-conftest would shadow the top-level `conftest` that tests
import by name (#1 gotcha). Both fakes append to one shared `calls` list, so a test can assert
that the put happened before the XADD.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, BinaryIO


@dataclass
class FakeBucket:
    calls: list[tuple] = field(default_factory=list)
    raises: BaseException | None = None
    puts: list[dict[str, Any]] = field(default_factory=list)

    def put_object(self, bucket_name: str, object_name: str, data: BinaryIO, length: int) -> None:
        self.calls.append(("put", bucket_name, object_name))
        if self.raises is not None:
            raise self.raises
        self.puts.append({"bucket": bucket_name, "key": object_name, "data": data.read(), "length": length})


@dataclass
class FakeRedis:
    calls: list[tuple] = field(default_factory=list)
    raises: BaseException | None = None
    entries: list[dict[str, Any]] = field(default_factory=list)

    def xadd(self, name: str, fields: dict[str, str], maxlen: int | None = None, approximate: bool = True) -> str:
        self.calls.append(("xadd", name))
        if self.raises is not None:
            raise self.raises
        entry_id = f"{len(self.entries) + 1}-0"
        self.entries.append(
            {"stream": name, "fields": dict(fields), "maxlen": maxlen, "approximate": approximate, "id": entry_id}
        )
        return entry_id


def fakes() -> tuple[FakeBucket, FakeRedis]:
    """A bucket and a Redis sharing one call log."""
    calls: list[tuple] = []
    return FakeBucket(calls=calls), FakeRedis(calls=calls)
