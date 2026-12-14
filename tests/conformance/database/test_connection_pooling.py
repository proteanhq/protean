import pytest

from protean.core.aggregate import BaseAggregate
from protean.core.unit_of_work import UnitOfWork
from protean.fields import String
from protean.port.database import DatabaseCapabilities


class Gauge(BaseAggregate):
    name: String(max_length=20)


@pytest.fixture(autouse=True)
def register_elements(test_domain):
    test_domain.register(Gauge)


@pytest.mark.requires(DatabaseCapabilities.CONNECTION_POOLING)
class TestConnectionPool:
    def test_an_open_unit_of_work_holds_a_pooled_connection(self, test_domain):
        database = test_domain.databases["default"]
        repo = test_domain.repository_for(Gauge)
        gauge = repo.add(Gauge(name="a"))

        with UnitOfWork():
            repo.get(gauge.id)
            during = database.health().pool

        assert during is not None
        assert during["checked_out"] == 1

    def test_a_closed_unit_of_work_returns_its_connection(self, test_domain):
        database = test_domain.databases["default"]
        repo = test_domain.repository_for(Gauge)
        gauge = repo.add(Gauge(name="a"))

        with UnitOfWork():
            repo.get(gauge.id)

        pool = database.health().pool
        assert pool is not None
        assert pool["checked_out"] == 0
        assert pool["checked_in"] >= 1
