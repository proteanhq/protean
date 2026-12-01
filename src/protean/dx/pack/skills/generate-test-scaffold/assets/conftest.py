"""Run the example test modules in this folder, each with the `domain` it defines."""

import pytest

from protean.integrations.pytest import DomainFixture


# Module scope, because each scaffold module defines its own domain.
@pytest.fixture(scope="module")
def app_fixture(request):
    domain = request.module.domain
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
