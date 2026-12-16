# --8<-- [start:library]
import pytest

from protean import Aggregate, Domain
from protean.fields import String


class Customer(Aggregate):
    name = String(required=True)


@pytest.fixture
def domain():
    domain = Domain(name="Library")
    domain.register(Customer)
    try:
        domain.init(traverse=False)
        with domain.domain_context():
            yield domain
    finally:
        domain.close()


def test_a_customer_is_saved(domain):
    domain.repository_for(Customer).add(Customer(name="Ada"))

    assert domain.repository_for(Customer).query.all().total == 1


# --8<-- [end:library]


# The fixture closes its domain, so the next test's domain registers Customer
# again. Without close() this test raises IncorrectUsageError.
def test_a_second_domain_registers_the_same_class(domain):
    assert domain.repository_for(Customer).query.all().total == 0
