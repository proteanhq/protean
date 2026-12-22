# --8<-- [start:full]
import pytest

from protean.integrations.pytest import DomainFixture


@pytest.fixture(scope="session")
def app_fixture():
    # pytest loads this file before the Protean plugin sets PROTEAN_ENV, so the
    # domain is imported here, after the plugin has run.
    from bookshelf import domain  # noqa: PLC0415

    domain.config["event_processing"] = "sync"
    domain.config["command_processing"] = "sync"

    fixture = DomainFixture(domain)
    fixture.setup()
    yield fixture
    fixture.teardown()


@pytest.fixture(autouse=True)
def _ctx(app_fixture):
    with app_fixture.domain_context():
        yield


# --8<-- [end:full]
