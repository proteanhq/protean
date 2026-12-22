"""Every live domain that holds or maps a class gives it one type string."""

from collections.abc import Iterator

import pytest

from protean import Aggregate, Domain, Event, EventHandler, handle
from protean.exceptions import IncorrectUsageError
from protean.fields import Identifier
from protean.utils.class_form import EXTERNAL_EVENT

pytestmark = pytest.mark.no_test_domain


class Order(Aggregate):
    pass


class Placed(Event, part_of=Order):
    order_id = Identifier()


class Invoice(Aggregate):
    pass


class Shipped(Event):
    order_id = Identifier()


class Packed(Event):
    order_id = Identifier()


class Repriced(Event):
    order_id = Identifier()


class Ledger(Aggregate):
    pass


class LedgerEvents(EventHandler, part_of=Ledger):
    @handle(Shipped)
    def shipped(self, event: Shipped) -> None:
        received.append(event.order_id)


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


@pytest.fixture
def depot() -> Iterator[Domain]:
    domain = Domain(name="Depot")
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
            "Domain `Shop` gives `Placed` the type string `Shop.Placed.v1`, "
            "and domain `Billing` gives it `Sales.Placed.v1`. Every live "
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
            "Domain `Shop` gives `Placed` the type string `Shop.Placed.v1`, "
            "and domain `Billing` gives it `Sales.Placed.v1`. Every live "
            "domain that holds or maps a class uses one type string for it."
        )


class TestTwoMappersOfAnUnheldClass:
    def test_another_string_raises_and_names_both(self) -> None:
        billing = Domain(name="Billing")
        audit = Domain(name="Audit")
        try:
            billing.register_external_event(Shipped, "Ship.Shipped.v1")

            with pytest.raises(IncorrectUsageError) as exc:
                audit.register_external_event(Shipped, "Ship.Shipped.v2")

            assert exc.value.args[0] == (
                "Domain `Billing` gives `Shipped` the type string "
                "`Ship.Shipped.v1`, and domain `Audit` gives it `Ship.Shipped.v2`. "
                "Every live domain that holds or maps a class uses one type "
                "string for it."
            )
            assert Shipped.__type__ == "Ship.Shipped.v1"

            audit.register_external_event(Shipped, "Ship.Shipped.v1")
            billing.close()
            audit.close()

            other = Domain(name="Other")
            try:
                other.register_external_event(Shipped, "Ship.Shipped.v2")
                assert Shipped.__type__ == "Ship.Shipped.v2"
            finally:
                other.close()
        finally:
            billing.close()
            audit.close()

    def test_the_same_string_succeeds(self) -> None:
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

    def test_the_producer_keeps_the_type_string_when_the_consumer_closes_first(
        self, shop: Domain, billing: Domain
    ) -> None:
        shop.init(traverse=False)
        billing.register_external_event(Placed, "Shop.Placed.v1")

        billing.close()

        assert Placed.__dict__["__type__"] == "Shop.Placed.v1"
        with shop.domain_context():
            order = Order()
            order.raise_(Placed(order_id=order.id))
            assert order._events[0]._metadata.headers.type == "Shop.Placed.v1"

    def test_a_consumer_maps_the_event_again_at_its_next_init(
        self, shop: Domain, billing: Domain
    ) -> None:
        shop.init(traverse=False)
        billing.register_external_event(Placed, "Shop.Placed.v1")
        billing.init(traverse=False)
        billing.close()

        billing.init(traverse=False)

        assert billing in Placed.__dict__[EXTERNAL_EVENT]
        _deliver(billing, "o-4")
        assert received == ["o-4"]

    def test_a_mapped_event_keeps_its_version_after_the_producer_closes(
        self,
    ) -> None:
        producer = Domain(name="Producer")
        consumer = Domain(name="Consumer")
        try:

            class Paid(Event, domain=producer, part_of=Order, version=2):
                order_id = Identifier()

            producer.register(Order)
            producer.init(traverse=False)
            consumer.register_external_event(Paid, "Producer.Paid.v2")
            consumer.init(traverse=False)

            producer.close()

            with consumer.domain_context():
                event = Paid(order_id="o-5")
            assert event._metadata.domain.version == 2
        finally:
            producer.close()
            consumer.close()


class TestAHolderThatMapsItsOwnEvent:
    def test_another_domain_maps_it_with_the_holder_s_string(
        self, shop: Domain, billing: Domain
    ) -> None:
        shop.init(traverse=False)
        shop.register_external_event(Placed, "Shop.Placed.v1")

        billing.register_external_event(Placed, "Shop.Placed.v1")

        assert shop._mapped_external[Placed] == "Shop.Placed.v1"
        assert billing._mapped_external[Placed] == "Shop.Placed.v1"
        assert Placed.__type__ == "Shop.Placed.v1"
        audit = Domain(name="Audit")
        try:
            with pytest.raises(IncorrectUsageError, match="Domain `Shop` gives"):
                audit.register_external_event(Placed, "Ext.Placed.v1")
        finally:
            audit.close()


class TestTwoDomainsWithOneName:
    def test_the_message_names_the_other_domain_as_another(self) -> None:
        first = Domain(name="Test")
        second = Domain(name="Test")
        try:
            first.register_external_event(Shipped, "Ship.Shipped.v1")

            with pytest.raises(IncorrectUsageError) as exc:
                second.register_external_event(Shipped, "Ship.Shipped.v2")

            assert exc.value.args[0].startswith(
                "Domain `Test` gives `Shipped` the type string `Ship.Shipped.v1`, "
                "and another domain named `Test` gives it `Ship.Shipped.v2`."
            )
        finally:
            first.close()
            second.close()


def _keys_for(domain: Domain, cls: type) -> list[str]:
    return [key for key, value in domain._events_and_commands.items() if value is cls]


class TestASecondStringFromOneDomain:
    def test_a_second_mapping_raises_and_changes_nothing(self, billing: Domain) -> None:
        billing.register_external_event(Shipped, "Old.Shipped.v1")

        with pytest.raises(IncorrectUsageError) as exc:
            billing.register_external_event(Shipped, "New.Shipped.v1")

        assert exc.value.args[0] == (
            "Domain `Billing` gives `Shipped` the type string `Old.Shipped.v1`, "
            "so it cannot also give it `New.Shipped.v1`. A domain gives a class "
            "one type string."
        )
        assert Shipped.__type__ == "Old.Shipped.v1"
        assert _keys_for(billing, Shipped) == ["Old.Shipped.v1"]
        assert billing._mapped_external[Shipped] == "Old.Shipped.v1"

    def test_a_second_mapping_after_close_raises_and_the_domain_stays_closed(
        self, depot: Domain
    ) -> None:
        depot.register_external_event(Shipped, "Old.Shipped.v1")
        depot.init(traverse=False)
        depot.close()

        with pytest.raises(IncorrectUsageError, match="cannot also give it"):
            depot.register_external_event(Shipped, "New.Shipped.v1")

        assert depot._closed is True
        assert "__type__" not in Shipped.__dict__
        assert depot._mapped_external == {Shipped: "Old.Shipped.v1"}
        assert "New.Shipped.v1" not in depot._events_and_commands

        depot.init(traverse=False)

        assert Shipped.__type__ == "Old.Shipped.v1"
        assert _keys_for(depot, Shipped) == ["Old.Shipped.v1"]

    def test_the_same_string_again_raises_nothing(self, depot: Domain) -> None:
        depot.register_external_event(Shipped, "Old.Shipped.v1")
        depot.register_external_event(Shipped, "Old.Shipped.v1")
        depot.close()

        depot.init(traverse=False)

        assert Shipped.__type__ == "Old.Shipped.v1"
        assert _keys_for(depot, Shipped) == ["Old.Shipped.v1"]

    def test_a_handler_keeps_the_first_string(self) -> None:
        books = Domain(name="Books")
        try:
            books.register(Ledger)
            books.register(LedgerEvents)
            books.register_external_event(Shipped, "Old.Shipped.v1")
            with pytest.raises(IncorrectUsageError, match="cannot also give it"):
                books.register_external_event(Shipped, "New.Shipped.v1")

            books.init(traverse=False)

            assert "Old.Shipped.v1" in LedgerEvents._handlers
            assert "New.Shipped.v1" not in LedgerEvents._handlers
            with books.domain_context():
                LedgerEvents._handle(Shipped(order_id="o-9"))
            assert received == ["o-9"]
        finally:
            books.close()


class TestAnotherStringForAHeldEvent:
    def test_a_mapping_after_init_raises_and_changes_nothing(
        self, shop: Domain
    ) -> None:
        shop.init(traverse=False)

        with pytest.raises(IncorrectUsageError) as exc:
            shop.register_external_event(Placed, "Other.Placed.v1")

        assert exc.value.args[0] == (
            "Domain `Shop` gives `Placed` the type string `Shop.Placed.v1`, "
            "so it cannot also give it `Other.Placed.v1`. A domain gives a "
            "class one type string."
        )
        assert Placed.__type__ == "Shop.Placed.v1"
        assert _keys_for(shop, Placed) == ["Shop.Placed.v1"]
        assert Placed not in shop._mapped_external

    def test_the_domain_s_own_string_raises_nothing(self, shop: Domain) -> None:
        shop.init(traverse=False)

        shop.register_external_event(Placed, "Shop.Placed.v1")

        assert Placed.__type__ == "Shop.Placed.v1"
        assert _keys_for(shop, Placed) == ["Shop.Placed.v1"]

    def test_a_mapping_before_init_raises(self, shop: Domain) -> None:
        with pytest.raises(IncorrectUsageError, match="cannot also give it"):
            shop.register_external_event(Placed, "Other.Placed.v1")

        assert Placed not in shop._mapped_external
        assert _keys_for(shop, Placed) == []
        assert "__type__" not in Placed.__dict__

    def test_a_mapping_after_close_raises_and_the_domain_stays_closed(
        self, shop: Domain
    ) -> None:
        shop.init(traverse=False)
        shop.close()

        with pytest.raises(IncorrectUsageError, match="cannot also give it"):
            shop.register_external_event(Placed, "Other.Placed.v1")

        assert shop._closed is True
        assert Placed not in shop._mapped_external
        assert "__type__" not in Placed.__dict__
        assert "Other.Placed.v1" not in shop._events_and_commands

        shop.init(traverse=False)

        assert Placed.__type__ == "Shop.Placed.v1"
        assert _keys_for(shop, Placed) == ["Shop.Placed.v1"]

    def test_a_versioned_event_after_close_keeps_its_versioned_string(
        self, shop: Domain
    ) -> None:
        shop.register(Repriced, part_of=Order, version=2)
        shop.init(traverse=False)
        shop.close()

        with pytest.raises(IncorrectUsageError, match="cannot also give it"):
            shop.register_external_event(Repriced, "Shop.Repriced.v1")
        assert shop._closed is True

        shop.register_external_event(Repriced, "Shop.Repriced.v2")

        assert Repriced.__type__ == "Shop.Repriced.v2"
        assert _keys_for(shop, Repriced) == ["Shop.Repriced.v2"]

    def test_a_mapping_before_registration_raises_at_init(self) -> None:
        domain = Domain(name="Store")
        try:
            domain.register_external_event(Packed, "Ext.Packed.v1")
            domain.register(Order)
            domain.register(Packed, part_of=Order)

            with pytest.raises(IncorrectUsageError) as exc:
                domain.init(traverse=False)

            assert exc.value.args[0] == (
                "Domain `Store` gives `Packed` the type string `Ext.Packed.v1`, "
                "so it cannot also give it `Store.Packed.v1`. A domain gives a "
                "class one type string."
            )
            assert _keys_for(domain, Packed) == ["Ext.Packed.v1"]
            assert Packed.__type__ == "Ext.Packed.v1"
        finally:
            domain.close()
