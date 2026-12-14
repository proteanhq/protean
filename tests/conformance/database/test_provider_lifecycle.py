import pytest

from protean.core.aggregate import BaseAggregate
from protean.fields import String
from protean.port.database import DatabaseCapabilities
from tests.shared import provider_adapter


class LifecycleUser(BaseAggregate):
    name: String(max_length=100, required=True)


@pytest.fixture(autouse=True)
def register_elements(test_domain):
    test_domain.register(LifecycleUser)
    test_domain.init(traverse=False)


@pytest.mark.requires(DatabaseCapabilities.CRUD, DatabaseCapabilities.FILTER)
class TestProviderIsAlive:
    def test_ping_after_initialization(self, test_domain):
        provider = test_domain.databases["default"]
        assert provider.ping() is True

    def test_ping_after_operations(self, test_domain):
        test_domain.repository_for(LifecycleUser).add(LifecycleUser(name="Alice"))
        results = test_domain.repository_for(LifecycleUser)._dao.query.all()
        assert results.total == 1

        provider = test_domain.databases["default"]
        assert provider.ping() is True

    def test_ping_after_multiple_operations(self, test_domain):
        for i in range(3):
            test_domain.repository_for(LifecycleUser).add(
                LifecycleUser(name=f"User-{i}")
            )

        results = test_domain.repository_for(LifecycleUser)._dao.query.all()
        assert results.total == 3

        provider = test_domain.databases["default"]
        assert provider.ping() is True


@pytest.mark.requires(DatabaseCapabilities.CRUD)
class TestProviderClose:
    """Teardown still needs the connection, so the test never calls ``close()``."""

    def test_close_is_callable(self, test_domain):
        provider = provider_adapter(test_domain, "default")
        assert callable(provider.close)
