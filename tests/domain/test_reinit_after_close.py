"""``init()`` after ``close()`` registers the domain's classes again."""

from collections.abc import Iterator

import pytest

from protean import Aggregate, Domain, Event
from protean.exceptions import IncorrectUsageError
from protean.fields import Identifier, String
from protean.utils.class_form import EXTERNAL_EVENT, HELD_BY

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

    def test_a_failed_init_leaves_every_class_released(
        self, domains: list[Domain]
    ) -> None:
        class Shipped(Event):
            order_id = Identifier()

        alpha = _domain(domains, "Alpha")
        alpha.register(Order)
        alpha.register_external_event(Shipped, "Ship.Shipped.v1")
        alpha.init(traverse=False)
        alpha.close()
        beta = _domain(domains, "Beta")
        beta.register_external_event(Shipped, "Ship.Shipped.v2")

        with pytest.raises(IncorrectUsageError, match="Domain `Beta` gives"):
            alpha.init(traverse=False)

        assert alpha._closed
        assert HELD_BY not in Order.__dict__
        assert alpha not in Shipped.__dict__[EXTERNAL_EVENT]
        beta.close()
        alpha.init(traverse=False)
        assert Order.__dict__[HELD_BY] is alpha
        assert Shipped.__type__ == "Ship.Shipped.v1"

    def test_a_retry_after_a_failed_registration_holds_every_class(
        self, domains: list[Domain], monkeypatch: pytest.MonkeyPatch
    ) -> None:
        alpha = _domain(domains, "Alpha")
        alpha.register(Order)
        alpha.register(Invoice)
        alpha.init(traverse=False)
        alpha.close()
        register_element = alpha._register_element

        def fail_on_invoice(element_type, element_cls, *args, **opts):  # type: ignore[no-untyped-def]
            if element_cls is Invoice:
                raise RuntimeError("Invoice failed to register")
            return register_element(element_type, element_cls, *args, **opts)

        monkeypatch.setattr(alpha, "_register_element", fail_on_invoice)
        with pytest.raises(RuntimeError, match="Invoice failed to register"):
            alpha.init(traverse=False)
        assert HELD_BY not in Order.__dict__
        monkeypatch.undo()

        alpha.init(traverse=False)

        assert Order.__dict__[HELD_BY] is alpha
        assert Invoice.__dict__[HELD_BY] is alpha

    def test_a_refused_registration_leaves_the_domain_closed(
        self, domains: list[Domain]
    ) -> None:
        alpha = _domain(domains, "Alpha")
        alpha.register(Order)
        alpha.init(traverse=False)
        alpha.close()
        beta = _domain(domains, "Beta")
        beta.register(Invoice)

        with pytest.raises(IncorrectUsageError, match="registered in domain `Beta`"):
            alpha.register(Invoice)

        assert alpha._closed
        assert HELD_BY not in Order.__dict__
        beta.register(Order)

    def test_an_external_event_mapping_makes_the_domain_live_again(
        self, domains: list[Domain]
    ) -> None:
        class Shipped(Event):
            order_id = Identifier()

        alpha = _domain(domains, "Alpha")
        alpha.register(Order)
        alpha.init(traverse=False)
        alpha.close()

        alpha.register_external_event(Shipped, "Ship.Shipped.v1")

        assert not alpha._closed
        assert Order.__dict__[HELD_BY] is alpha
        beta = _domain(domains, "Beta")
        with pytest.raises(IncorrectUsageError, match="Domain `Alpha` gives"):
            beta.register_external_event(Shipped, "Ship.Shipped.v2")
        assert Shipped.__type__ == "Ship.Shipped.v1"

    def test_a_refused_external_event_mapping_leaves_the_domain_closed(
        self, domains: list[Domain]
    ) -> None:
        class Shipped(Event):
            order_id = Identifier()

        alpha = _domain(domains, "Alpha")
        alpha.register(Order)
        alpha.init(traverse=False)
        alpha.close()
        beta = _domain(domains, "Beta")
        beta.register_external_event(Shipped, "Ship.Shipped.v1")

        with pytest.raises(IncorrectUsageError, match="Domain `Beta` gives"):
            alpha.register_external_event(Shipped, "Ship.Shipped.v2")

        assert alpha._closed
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

    def test_keeps_the_stream_category_the_factory_built(
        self, domains: list[Domain]
    ) -> None:
        # The factory builds a new class, so the earliest values of that class
        # already carry the first domain's prefix, and the declared option
        # lives only in the first registration.
        alpha = _domain(domains, "Alpha")

        @alpha.aggregate(stream_category="baskets")
        class Basket:
            name = String()

        alpha.init(traverse=False)
        alpha.close()

        assert Basket.meta_.stream_category == "alpha::baskets"
        beta = _domain(domains, "Beta")
        beta.register(Basket)
        beta.init(traverse=False)
        assert Basket.meta_.stream_category == "beta::basket"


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
