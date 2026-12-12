"""``init()`` after ``close()`` registers the domain's classes again."""

from collections.abc import Iterator

import pytest

from protean import Aggregate, Domain, Event
from protean.exceptions import IncorrectUsageError
from protean.fields import Identifier, String
from protean.utils.class_form import HELD_BY

# The folder fixtures copy a package tree and close the domains they build.
from tests.domain.test_folder_assignment import (  # noqa: F401
    _records,
    no_other_claims,
    trees,
)

pytestmark = pytest.mark.no_test_domain


class Order(Aggregate, stream_category="orders"):
    name = String()


class Placed(Event, part_of=Order):
    order_id = Identifier()


class Invoice(Aggregate):
    number = String()


@pytest.fixture
def domains() -> Iterator[list[Domain]]:
    built: list[Domain] = []
    yield built
    for domain in built:
        domain.close()


def _domain(domains: list[Domain], name: str) -> Domain:
    domain = Domain(name=name)
    domains.append(domain)
    return domain


def _placed_stream(domain: Domain) -> tuple[str, str]:
    """Return the stream of an event a new order raises, and the order's id."""
    with domain.domain_context():
        order = Order(name="Tea")
        order.raise_(Placed(order_id=order.id))
        return order._events[0]._metadata.headers.stream, order.id


class TestInitAfterClose:
    def test_events_go_to_the_domain_s_stream_once_prefixed(
        self, domains: list[Domain]
    ) -> None:
        alpha = _domain(domains, "Alpha")
        alpha.register(Order)
        alpha.register(Placed)
        alpha.init(traverse=False)
        alpha.close()

        alpha.init(traverse=False)

        assert Order.meta_.stream_category == "alpha::orders"
        stream, order_id = _placed_stream(alpha)
        assert stream == f"alpha::orders-{order_id}"
        assert Placed.__type__ == "Alpha.Placed.v1"

    def test_the_domain_holds_its_classes_again(self, domains: list[Domain]) -> None:
        alpha = _domain(domains, "Alpha")
        alpha.register(Order)
        alpha.init(traverse=False)
        alpha.close()
        alpha.init(traverse=False)
        beta = _domain(domains, "Beta")

        with pytest.raises(IncorrectUsageError, match="registered in domain `Alpha`"):
            beta.register(Order)

        assert Order.__dict__[HELD_BY] is alpha

    def test_a_class_another_live_domain_holds_now_raises(
        self, domains: list[Domain]
    ) -> None:
        alpha = _domain(domains, "Alpha")
        alpha.register(Order)
        alpha.register(Invoice)
        alpha.init(traverse=False)
        alpha.close()
        beta = _domain(domains, "Beta")
        beta.register(Invoice)

        with pytest.raises(IncorrectUsageError) as exc:
            alpha.init(traverse=False)

        assert exc.value.args[0] == (
            "`Invoice` is registered in domain `Beta`, so domain `Alpha` cannot "
            "register it. A class belongs to one live domain at a time. Close "
            "domain `Beta` first."
        )
        assert Invoice.__dict__[HELD_BY] is beta
        assert HELD_BY not in Order.__dict__


class TestADecoratedClass:
    def test_moves_to_another_domain_and_back(self, domains: list[Domain]) -> None:
        alpha = _domain(domains, "Alpha")

        @alpha.aggregate
        class Basket:
            name = String()

        alpha.init(traverse=False)
        alpha.close()
        beta = _domain(domains, "Beta")
        beta.register(Basket)
        beta.init(traverse=False)
        assert Basket.meta_.stream_category == "beta::basket"
        beta.close()

        alpha.init(traverse=False)

        assert Basket.meta_.stream_category == "alpha::basket"


class TestAFolder:
    def test_a_second_domain_on_the_folder_registers_each_class(
        self, request: pytest.FixtureRequest
    ) -> None:
        folder_trees = request.getfixturevalue("trees")
        folder_trees.copy("depths")
        first = folder_trees.domain("fa_shop", "Shop")
        first.init()
        order_cls = folder_trees.module("fa_shop.orders.order").Order
        item_cls = folder_trees.module("fa_shop.orders.items.item").Item
        first.close()

        second = folder_trees.domain("fa_shop", "Shop")
        second.init()

        assert {order_cls, item_cls} <= _records(second)
        assert order_cls.__dict__[HELD_BY] is second
        assert order_cls.meta_.stream_category == "shop::order"
