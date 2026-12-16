# --8<-- [start:fixture]
import pytest
from refunds.domain import domain

from protean.integrations.pytest import DomainFixture


@pytest.fixture(scope="session")
def app_fixture():
    fixture = DomainFixture(domain)
    fixture.setup()
    yield fixture
    fixture.teardown()


@pytest.fixture
def test_domain(app_fixture):
    with app_fixture.domain_context():
        yield domain


# --8<-- [end:fixture]
