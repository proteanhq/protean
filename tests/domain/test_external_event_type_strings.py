"""Every live domain that holds or maps a class gives it one type string."""

from collections.abc import Iterator

import pytest

from protean import (
    Aggregate,
    Command,
    Domain,
    Event,
    EventHandler,
    ProcessManager,
    handle,
)
from protean.exceptions import IncorrectUsageError
from protean.utils.class_form import EXTERNAL_EVENT

pytestmark = pytest.mark.no_test_domain


class Order(Aggregate):
    pass


class Placed(Event, part_of=Order):
    order_id: str | None = None


class Invoice(Aggregate):
    pass


class Shipped(Event):
    order_id: str | None = None


class Packed(Event, part_of=Order):
    order_id: str | None = None


class Repriced(Event, part_of=Order, version=2):
    order_id: str | None = None


class Ledger(Aggregate):
    pass


class LedgerEvents(EventHandler, part_of=Ledger):
    @handle(Shipped)
    def shipped(self, event: Shipped) -> None:
        received.append(event.order_id)


class Invoiced(Event, part_of=Invoice):
    order_id: str | None = None


class Bill(Command, part_of=Invoice):
    order_id: str | None = None


class Adjusted(Event, part_of=Invoice):
    order_id: str | None = None


class ShippedA(Event):
    order_id: str | None = None


class ShippedB(Event):
    order_id: str | None = None


class Account(Aggregate, fact_events=True):
    pass


class InvoiceFlow(ProcessManager, aggregates=[Invoice]):
    order_id: str | None = None

    @handle(Invoiced, start=True, correlate="order_id")
    def invoiced(self, event: Invoiced) -> None:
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
                order_id: str | None = None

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
        shop.register(Repriced)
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
            domain.register(Packed)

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


@pytest.fixture
def invoicing() -> Iterator[Domain]:
    domain = Domain(name="Billing")
    domain.register(Invoice)
    yield domain
    domain.close()


held_classes = pytest.mark.parametrize(
    ("held", "type_string", "label"),
    [
        (Invoiced, "Billing.Invoiced.v1", f"event {__name__}.Invoiced"),
        (Bill, "Billing.Bill.v1", f"command {__name__}.Bill"),
    ],
)


def _two_classes(type_string: str, first: str, second: str) -> str:
    return (
        f"Domain `Billing` gives the type string `{type_string}` to the {first}, "
        f"so it cannot also give it to the {second}. A type string names one "
        "class in a domain."
    )


SHIPPED_A = f"event {__name__}.ShippedA"

generated_classes = pytest.mark.parametrize(
    ("elements", "type_string", "label"),
    [
        (
            (Account,),
            "Billing.AccountFactEvent.v1",
            f"fact event of aggregate {__name__}.Account",
        ),
        (
            (Invoiced, InvoiceFlow),
            "Billing._InvoiceFlowTransition.v1",
            f"transition event of process manager {__name__}.InvoiceFlow",
        ),
    ],
    ids=["fact-event", "transition-event"],
)


class TestOneTypeStringForTwoClasses:
    def test_a_second_mapping_raises_and_changes_nothing(self, depot: Domain) -> None:
        depot.register_external_event(ShippedA, "X.Shipped.v1")

        with pytest.raises(IncorrectUsageError) as exc:
            depot.register_external_event(ShippedB, "X.Shipped.v1")

        assert exc.value.args[0] == (
            "Domain `Depot` gives the type string `X.Shipped.v1` to the event "
            f"{__name__}.ShippedA, so it cannot also give it to the event "
            f"{__name__}.ShippedB. A type string names one class in a domain."
        )
        assert depot._events_and_commands["X.Shipped.v1"] is ShippedA
        assert ShippedA.__type__ == "X.Shipped.v1"
        assert "__type__" not in ShippedB.__dict__
        assert ShippedB not in depot._mapped_external

    def test_a_second_mapping_after_close_raises_and_the_domain_stays_closed(
        self, depot: Domain
    ) -> None:
        depot.register_external_event(ShippedA, "X.Shipped.v1")
        depot.init(traverse=False)
        depot.close()

        with pytest.raises(IncorrectUsageError, match="names one class"):
            depot.register_external_event(ShippedB, "X.Shipped.v1")

        assert depot._closed is True
        assert ShippedB not in depot._mapped_external
        assert "__type__" not in ShippedB.__dict__

        depot.init(traverse=False)

        assert depot._events_and_commands["X.Shipped.v1"] is ShippedA

    def test_two_domains_can_map_two_classes_under_one_string(
        self, depot: Domain
    ) -> None:
        yard = Domain(name="Yard")
        try:
            depot.register_external_event(ShippedA, "X.Shipped.v1")
            yard.register_external_event(ShippedB, "X.Shipped.v1")
            depot.init(traverse=False)
            yard.init(traverse=False)

            assert depot._events_and_commands["X.Shipped.v1"] is ShippedA
            assert yard._events_and_commands["X.Shipped.v1"] is ShippedB
        finally:
            yard.close()

    @held_classes
    def test_a_mapping_to_a_held_class_s_string_after_init_raises(
        self, invoicing: Domain, held: type, type_string: str, label: str
    ) -> None:
        invoicing.register(held)
        invoicing.init(traverse=False)

        with pytest.raises(IncorrectUsageError) as exc:
            invoicing.register_external_event(ShippedA, type_string)

        assert exc.value.args[0] == _two_classes(type_string, label, SHIPPED_A)
        assert invoicing._events_and_commands[type_string] is held
        assert "__type__" not in ShippedA.__dict__
        assert ShippedA not in invoicing._mapped_external

    @held_classes
    def test_a_mapping_to_a_held_class_s_string_before_init_raises(
        self, invoicing: Domain, held: type, type_string: str, label: str
    ) -> None:
        invoicing.register(held)

        with pytest.raises(IncorrectUsageError, match="names one class"):
            invoicing.register_external_event(ShippedA, type_string)

        assert ShippedA not in invoicing._mapped_external
        assert type_string not in invoicing._events_and_commands

    @held_classes
    def test_a_held_class_that_takes_a_mapped_string_raises_at_init(
        self, invoicing: Domain, held: type, type_string: str, label: str
    ) -> None:
        invoicing.register_external_event(ShippedA, type_string)
        invoicing.register(held)

        with pytest.raises(IncorrectUsageError) as exc:
            invoicing.init(traverse=False)

        assert exc.value.args[0] == _two_classes(type_string, SHIPPED_A, label)
        assert invoicing._events_and_commands[type_string] is ShippedA
        assert ShippedA.__type__ == type_string
        assert "__type__" not in held.__dict__

    @generated_classes
    def test_a_generated_class_that_takes_a_mapped_string_raises_at_init(
        self,
        invoicing: Domain,
        elements: tuple[type, ...],
        type_string: str,
        label: str,
    ) -> None:
        invoicing.register_external_event(ShippedA, type_string)
        for element in elements:
            invoicing.register(element)

        with pytest.raises(IncorrectUsageError) as exc:
            invoicing.init(traverse=False)

        assert exc.value.args[0] == _two_classes(type_string, SHIPPED_A, label)
        assert invoicing._events_and_commands[type_string] is ShippedA
        assert ShippedA.__type__ == type_string

    @generated_classes
    def test_a_mapping_to_a_generated_class_s_string_before_init_raises(
        self,
        invoicing: Domain,
        elements: tuple[type, ...],
        type_string: str,
        label: str,
    ) -> None:
        for element in elements:
            invoicing.register(element)

        with pytest.raises(IncorrectUsageError) as exc:
            invoicing.register_external_event(ShippedA, type_string)

        assert exc.value.args[0] == _two_classes(type_string, label, SHIPPED_A)
        assert ShippedA not in invoicing._mapped_external

    @generated_classes
    def test_a_mapping_to_a_generated_class_s_string_after_init_raises(
        self,
        invoicing: Domain,
        elements: tuple[type, ...],
        type_string: str,
        label: str,
    ) -> None:
        for element in elements:
            invoicing.register(element)
        invoicing.init(traverse=False)

        with pytest.raises(IncorrectUsageError) as exc:
            invoicing.register_external_event(ShippedA, type_string)

        assert exc.value.args[0] == _two_classes(type_string, label, SHIPPED_A)
        owner = elements[-1]
        generated = getattr(owner, "_fact_event_cls", None) or (
            owner._transition_event_cls
        )
        assert invoicing._events_and_commands[type_string] is generated
        assert ShippedA not in invoicing._mapped_external
        assert "__type__" not in ShippedA.__dict__

    def test_a_refused_init_sets_no_type_string(self, invoicing: Domain) -> None:
        invoicing.register(Adjusted)
        invoicing.register_external_event(ShippedA, "Billing.Invoiced.v1")
        invoicing.register(Invoiced)

        with pytest.raises(IncorrectUsageError, match="names one class"):
            invoicing.init(traverse=False)

        assert "__type__" not in Adjusted.__dict__
        assert "Billing.Adjusted.v1" not in invoicing._events_and_commands

    def test_a_refused_transition_event_sets_no_type_string(
        self, invoicing: Domain
    ) -> None:
        invoicing.register_external_event(ShippedA, "Billing._InvoiceFlowTransition.v1")
        invoicing.register(Adjusted)
        invoicing.register(Invoiced)
        invoicing.register(InvoiceFlow)

        with pytest.raises(IncorrectUsageError, match="names one class"):
            invoicing.init(traverse=False)

        assert "__type__" not in Adjusted.__dict__
        assert "Billing.Adjusted.v1" not in invoicing._events_and_commands

    @pytest.mark.parametrize("version", ["v1", "v2"])
    def test_a_mapping_under_any_version_of_a_held_class_s_string_raises_at_init(
        self, invoicing: Domain, version: str
    ) -> None:
        invoicing.register_external_event(ShippedA, f"Billing.Adjusted.{version}")
        invoicing.register(Adjusted, version=2)

        with pytest.raises(IncorrectUsageError) as exc:
            invoicing.init(traverse=False)

        assert exc.value.args[0] == _two_classes(
            f"Billing.Adjusted.{version}", SHIPPED_A, f"event {__name__}.Adjusted"
        )
        assert "__type__" not in Adjusted.__dict__

    def test_a_generated_class_mapped_under_its_own_string_raises_nothing(
        self, invoicing: Domain
    ) -> None:
        invoicing.register(Account)
        invoicing.register(Invoiced)
        invoicing.register(InvoiceFlow)
        invoicing.init(traverse=False)
        fact_event = Account._fact_event_cls
        transition_event = InvoiceFlow._transition_event_cls
        assert transition_event is not None

        invoicing.register_external_event(fact_event, fact_event.__type__)
        invoicing.register_external_event(transition_event, transition_event.__type__)

        assert invoicing._events_and_commands["Billing.AccountFactEvent.v1"] is (
            fact_event
        )
        assert invoicing._mapped_external[transition_event] == (
            "Billing._InvoiceFlowTransition.v1"
        )

    @pytest.mark.parametrize("close_first", [False, True], ids=["live", "closed"])
    def test_a_generated_class_mapped_under_its_own_string_survives_another_init(
        self, invoicing: Domain, close_first: bool
    ) -> None:
        invoicing.register(Account)
        invoicing.register(Invoiced)
        invoicing.register(InvoiceFlow)
        invoicing.init(traverse=False)
        fact_event = Account._fact_event_cls
        transition_event = InvoiceFlow._transition_event_cls
        assert transition_event is not None
        invoicing.register_external_event(fact_event, fact_event.__type__)
        invoicing.register_external_event(transition_event, transition_event.__type__)
        if close_first:
            invoicing.close()

        invoicing.init(traverse=False)

        assert invoicing._events_and_commands["Billing.AccountFactEvent.v1"] is (
            Account._fact_event_cls
        )
        assert invoicing._events_and_commands["Billing._InvoiceFlowTransition.v1"] is (
            InvoiceFlow._transition_event_cls
        )

    def test_a_held_class_that_takes_a_mapped_string_raises_on_reopen(
        self, invoicing: Domain
    ) -> None:
        invoicing.register_external_event(ShippedA, "Billing.Invoiced.v1")
        invoicing.register(Invoiced)
        with pytest.raises(IncorrectUsageError, match="names one class"):
            invoicing.init(traverse=False)
        invoicing.close()

        with pytest.raises(IncorrectUsageError, match="names one class"):
            invoicing.register(Adjusted)

        assert invoicing._closed is True

    def test_a_fact_event_from_a_register_option_is_refused_after_close(
        self,
    ) -> None:
        domain = Domain(name="Billing")
        try:
            domain.register(Invoice, fact_events=True)
            domain.init(traverse=False)
            domain.close()

            with pytest.raises(IncorrectUsageError) as exc:
                domain.register_external_event(ShippedA, "Billing.InvoiceFactEvent.v1")

            assert exc.value.args[0] == _two_classes(
                "Billing.InvoiceFactEvent.v1",
                f"fact event of aggregate {__name__}.Invoice",
                SHIPPED_A,
            )
            assert domain._closed is True
        finally:
            domain.close()

    def test_a_retained_fact_event_keeps_its_string_after_fact_events_turns_off(
        self,
    ) -> None:
        domain = Domain(name="Billing")
        try:
            domain.register(Invoice, fact_events=True)
            domain.init(traverse=False)
            domain.close()
            domain.register(Invoice, fact_events=False)

            with pytest.raises(IncorrectUsageError) as exc:
                domain.register_external_event(ShippedA, "Billing.InvoiceFactEvent.v1")

            assert exc.value.args[0] == _two_classes(
                "Billing.InvoiceFactEvent.v1",
                f"fact event of aggregate {__name__}.Invoice",
                SHIPPED_A,
            )
            assert ShippedA not in domain._mapped_external
        finally:
            domain.close()

    def test_an_event_registered_as_auto_generated_keeps_its_string(
        self, invoicing: Domain
    ) -> None:
        invoicing.register(Invoiced, auto_generated=True)

        with pytest.raises(IncorrectUsageError) as exc:
            invoicing.register_external_event(ShippedA, "Billing.Invoiced.v1")

        assert exc.value.args[0] == _two_classes(
            "Billing.Invoiced.v1", f"event {__name__}.Invoiced", SHIPPED_A
        )
        assert ShippedA not in invoicing._mapped_external

    def test_the_checks_use_the_type_string_form_of_the_domain_name(self) -> None:
        domain = Domain(name="billing service")
        try:
            prefix = domain.camel_case_name
            assert prefix != domain.name
            domain.register(Invoice)
            domain.register_external_event(
                ShippedA, f"{prefix}._InvoiceFlowTransition.v1"
            )
            domain.register(Invoiced)
            domain.register(InvoiceFlow)

            with pytest.raises(IncorrectUsageError, match="names one class"):
                domain.init(traverse=False)
            with pytest.raises(IncorrectUsageError, match="names one class"):
                domain.register_external_event(ShippedB, f"{prefix}.Invoiced.v2")
        finally:
            domain.close()

    def test_an_event_of_a_process_manager_cannot_take_its_transition_string(
        self, invoicing: Domain
    ) -> None:
        class Escalated(Event, part_of=InvoiceFlow):
            order_id: str | None = None

        invoicing.register(Invoiced)
        invoicing.register(InvoiceFlow)
        invoicing.init(traverse=False)

        with pytest.raises(IncorrectUsageError) as exc:
            invoicing.register_external_event(
                Escalated, "Billing._InvoiceFlowTransition.v1"
            )

        assert exc.value.args[0] == _two_classes(
            "Billing._InvoiceFlowTransition.v1",
            f"transition event of process manager {__name__}.InvoiceFlow",
            f"event {__name__}.{Escalated.__qualname__}",
        )
        transition_event = invoicing._events_and_commands[
            "Billing._InvoiceFlowTransition.v1"
        ]
        assert transition_event is InvoiceFlow._transition_event_cls

    @pytest.mark.parametrize("version", ["v1", "v2", "v3"])
    def test_every_version_of_a_held_class_s_string_raises(
        self, invoicing: Domain, version: str
    ) -> None:
        invoicing.register(Adjusted, version=2)
        invoicing.init(traverse=False)

        with pytest.raises(IncorrectUsageError, match="names one class"):
            invoicing.register_external_event(ShippedA, f"Billing.Adjusted.{version}")

        assert ShippedA not in invoicing._mapped_external
        assert "__type__" not in ShippedA.__dict__

    def test_another_domain_s_string_with_a_held_class_name_raises_nothing(
        self, invoicing: Domain
    ) -> None:
        invoicing.register(Adjusted)
        invoicing.init(traverse=False)

        invoicing.register_external_event(ShippedA, "Ledger.Adjusted.v1")

        assert invoicing._events_and_commands["Ledger.Adjusted.v1"] is ShippedA
        assert invoicing._events_and_commands["Billing.Adjusted.v1"] is Adjusted

    def test_the_same_class_and_string_again_raises_nothing(
        self, depot: Domain
    ) -> None:
        depot.register_external_event(ShippedA, "X.Shipped.v1")
        depot.register_external_event(ShippedA, "X.Shipped.v1")
        depot.init(traverse=False)

        assert depot._events_and_commands["X.Shipped.v1"] is ShippedA
        assert ShippedA.__type__ == "X.Shipped.v1"

    def test_every_version_of_a_self_mapped_event_raises_after_close(
        self, invoicing: Domain
    ) -> None:
        invoicing.register(Adjusted, version=2)
        invoicing.register_external_event(Adjusted, "Billing.Adjusted.v2")
        invoicing.init(traverse=False)
        invoicing.close()

        for version in ["v1", "v2"]:
            with pytest.raises(IncorrectUsageError, match="names one class"):
                invoicing.register_external_event(
                    ShippedA, f"Billing.Adjusted.{version}"
                )

        assert invoicing._closed is True

    def test_a_new_version_at_a_later_init_keeps_its_string(
        self, invoicing: Domain
    ) -> None:
        invoicing.register(Adjusted)
        invoicing.init(traverse=False)
        invoicing.close()
        invoicing.register(Adjusted, version=2)

        with pytest.raises(IncorrectUsageError, match="names one class"):
            invoicing.register_external_event(ShippedA, "Billing.Adjusted.v2")

        invoicing.init(traverse=False)

        with pytest.raises(IncorrectUsageError, match="names one class"):
            invoicing.register_external_event(ShippedA, "Billing.Adjusted.v2")

        assert invoicing._events_and_commands["Billing.Adjusted.v2"] is Adjusted
        assert "__type__" not in ShippedA.__dict__
