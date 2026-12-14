"""A write through a repository outside a domain context names the missing context."""

import pytest

from protean import Aggregate, Domain
from protean.fields import Identifier

NO_CONTEXT = "No active domain context"


def _build_domain() -> tuple[Domain, type]:
    domain = Domain(name="WriteOutsideContext")

    class Order(Aggregate, domain=domain):
        order_id: Identifier(identifier=True)

    return domain, Order


@pytest.fixture
def built():
    domain, order_cls = _build_domain()
    yield domain, order_cls
    domain.close()


@pytest.mark.no_test_domain
def test_add_before_init_outside_context_names_the_missing_context(built):
    domain, Order = built

    with pytest.raises(AttributeError) as exc_info:
        domain.repository_for(Order).add(Order(order_id="1"))

    message = str(exc_info.value)
    assert NO_CONTEXT in message
    assert "domain.domain_context()" in message
    assert exc_info.value.name == "databases"


@pytest.mark.no_test_domain
def test_add_after_init_outside_context_names_the_missing_context(built):
    domain, Order = built
    domain.init(traverse=False)

    with pytest.raises(AttributeError) as exc_info:
        domain.repository_for(Order).add(Order(order_id="1"))

    message = str(exc_info.value)
    assert NO_CONTEXT in message
    assert "domain.domain_context()" in message
    assert exc_info.value.name == "databases"


@pytest.mark.no_test_domain
def test_add_inside_context_succeeds(built):
    domain, Order = built
    domain.init(traverse=False)

    with domain.domain_context():
        domain.repository_for(Order).add(Order(order_id="1"))
        assert domain.repository_for(Order).get("1").order_id == "1"


@pytest.mark.no_test_domain
def test_read_with_no_rows_outside_context_still_works(built):
    domain, Order = built
    domain.init(traverse=False)

    assert domain.repository_for(Order).query.all().items == []


@pytest.mark.no_test_domain
def test_read_returning_a_row_outside_context_names_the_missing_context(built):
    domain, Order = built
    domain.init(traverse=False)
    with domain.domain_context():
        domain.repository_for(Order).add(Order(order_id="1"))

    with pytest.raises(AttributeError) as exc_info:
        domain.repository_for(Order).get("1")

    assert NO_CONTEXT in str(exc_info.value)
    assert exc_info.value.name == "event_store"
