import pytest

from protean import Aggregate
from protean.core.unit_of_work import UnitOfWork
from protean.fields import field
from protean.port.database import DatabaseCapabilities
from protean.port.health import PoolStats


class Gauge(Aggregate):
    name: str | None = field(max_length=20, default=None)


@pytest.fixture(autouse=True)
def register_elements(test_domain):
    test_domain.register(Gauge)


def _skip_without_counters(pool: PoolStats | None) -> None:
    # A pool may keep no counters, such as in-memory SQLite's SingletonThreadPool.
    if pool is None:
        pytest.skip("the provider's pool keeps no counters")


@pytest.mark.requires(
    DatabaseCapabilities.CRUD, DatabaseCapabilities.CONNECTION_POOLING
)
class TestConnectionPool:
    def test_an_open_unit_of_work_holds_a_pooled_connection(self, test_domain):
        database = test_domain.databases["default"]
        repo = test_domain.repository_for(Gauge)
        gauge = repo.add(Gauge(name="a"))

        with UnitOfWork():
            repo.get(gauge.id)
            during = database.health().pool

        _skip_without_counters(during)
        assert during["checked_out"] == 1

    def test_a_closed_unit_of_work_returns_its_connection(self, test_domain):
        database = test_domain.databases["default"]
        repo = test_domain.repository_for(Gauge)
        gauge = repo.add(Gauge(name="a"))

        with UnitOfWork():
            repo.get(gauge.id)

        pool = database.health().pool
        _skip_without_counters(pool)
        assert pool["checked_out"] == 0
        assert pool["checked_in"] >= 1
