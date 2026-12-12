"""Every live domain that holds or maps a class gives it one type string."""

from collections.abc import Iterator

import pytest

from protean import Aggregate, Domain, Event, EventHandler, handle
from protean.exceptions import IncorrectUsageError
from protean.fields import Identifier

pytestmark = pytest.mark.no_test_domain


class Order(Aggregate):
    pass


class Placed(Event, part_of=Order):
    order_id = Identifier()


class Invoice(Aggregate):
    pass


received: list[str] = []


class InvoiceEvents(EventHandler, part_of=Invoice):
    @handle(Placed)
    def placed(self, event: Placed) -> None:
        received.append(event.order_id)


@pytest.fixture(autouse=True)
def _reset_received() -> None:
    received.clear()


@pytest.fixture
def shop() -> Iterator[Domain]:
    domain = Domain(name="Shop")
    domain.register(Order)
    domain.register(Placed)
    yield domain
    domain.close()


@pytest.fixture
def billing() -> Iterator[Domain]:
    domain = Domain(name="Billing")
    domain.register(Invoice)
    domain.register(InvoiceEvents)
    yield domain
    domain.close()


def _deliver(domain: Domain, order_id: str) -> None:
    """Hand the consumer's handler a ``Placed`` event by its type string."""
    assert domain._events_and_commands["Shop.Placed.v1"] is Placed
    assert "Shop.Placed.v1" in InvoiceEvents._handlers
    with domain.domain_context():
        InvoiceEvents._handle(Placed(order_id=order_id))


class TestTheSameString:
    def test_a_consumer_maps_after_the_producer_s_init(
        self, shop: Domain, billing: Domain
    ) -> None:
        shop.init(traverse=False)

        billing.register_external_event(Placed, "Shop.Placed.v1")
        billing.init(traverse=False)

        assert Placed.__type__ == "Shop.Placed.v1"
        _deliver(billing, "o-1")
        assert received == ["o-1"]

    def test_a_consumer_maps_and_inits_before_the_producer_s_init(
        self, shop: Domain, billing: Domain
    ) -> None:
        billing.register_external_event(Placed, "Shop.Placed.v1")
        billing.init(traverse=False)

        shop.init(traverse=False)

        with shop.domain_context():
            order = Order()
            order.raise_(Placed(order_id=order.id))
            assert order._events[0]._metadata.headers.type == "Shop.Placed.v1"
        _deliver(billing, "o-2")
        assert received == ["o-2"]


class TestAnotherString:
    def test_a_mapping_after_the_producer_s_init_raises(
        self, shop: Domain, billing: Domain
    ) -> None:
        shop.init(traverse=False)

        with pytest.raises(IncorrectUsageError) as exc:
            billing.register_external_event(Placed, "Sales.Placed.v1")

        assert exc.value.args[0] == (
            "`Placed` has type string `Shop.Placed.v1` in domain `Shop`, so "
            "domain `Billing` cannot give it `Sales.Placed.v1`. Every live "
            "domain that holds or maps a class uses one type string for it."
        )
        assert Placed.__type__ == "Shop.Placed.v1"

    def test_a_mapping_before_the_producer_s_init_raises_at_that_init(
        self, shop: Domain, billing: Domain
    ) -> None:
        billing.register_external_event(Placed, "Sales.Placed.v1")

        with pytest.raises(IncorrectUsageError) as exc:
            shop.init(traverse=False)

        assert exc.value.args[0] == (
            "`Placed` has type string `Shop.Placed.v1` in domain `Shop`, so "
            "domain `Billing` cannot give it `Sales.Placed.v1`. Every live "
            "domain that holds or maps a class uses one type string for it."
        )


class TestTwoMappersOfAnUnheldClass:
    def test_another_string_raises_and_names_both(self) -> None:
        class Shipped(Event):
            order_id = Identifier()

        billing = Domain(name="Billing")
        audit = Domain(name="Audit")
        try:
            billing.register_external_event(Shipped, "Ship.Shipped.v1")

            with pytest.raises(IncorrectUsageError) as exc:
                audit.register_external_event(Shipped, "Ship.Shipped.v2")

            assert exc.value.args[0] == (
                "`Shipped` has type string `Ship.Shipped.v1` in domain `Billing`, "
                "so domain `Audit` cannot give it `Ship.Shipped.v2`. Every live "
                "domain that holds or maps a class uses one type string for it."
            )
            assert Shipped.__type__ == "Ship.Shipped.v1"

            audit.register_external_event(Shipped, "Ship.Shipped.v1")
            billing.close()
            audit.close()

            other = Domain(name="Other")
            other.register_external_event(Shipped, "Ship.Shipped.v2")
            assert Shipped.__type__ == "Ship.Shipped.v2"
            other.close()
        finally:
            billing.close()
            audit.close()

    def test_the_same_string_succeeds(self) -> None:
        class Shipped(Event):
            order_id = Identifier()

        billing = Domain(name="Billing")
        audit = Domain(name="Audit")
        try:
            billing.register_external_event(Shipped, "Ship.Shipped.v1")
            audit.register_external_event(Shipped, "Ship.Shipped.v1")

            assert Shipped.__type__ == "Ship.Shipped.v1"
        finally:
            billing.close()
            audit.close()


class TestClosing:
    def test_the_last_live_domain_to_close_removes_the_type_string(
        self, shop: Domain, billing: Domain
    ) -> None:
        shop.init(traverse=False)
        billing.register_external_event(Placed, "Shop.Placed.v1")
        billing.init(traverse=False)

        shop.close()

        assert Placed.__dict__["__type__"] == "Shop.Placed.v1"
        _deliver(billing, "o-3")
        assert received == ["o-3"]

        billing.close()

        assert "__type__" not in Placed.__dict__
