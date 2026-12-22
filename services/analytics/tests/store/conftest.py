import pytest
from store.store_helpers import FakeClock

from analytics.store import Store


@pytest.fixture
def clock():
    return FakeClock()


@pytest.fixture
def store(tmp_path, clock):
    created = Store(tmp_path / "analytics.db", now=clock)
    created.migrate()
    return created
