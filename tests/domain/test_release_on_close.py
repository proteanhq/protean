"""``close()`` gives each class the domain held back the values it had before registration."""

from collections.abc import Iterator
from typing import Any

import pytest

from protean import (
    Aggregate,
    ApplicationService,
    Command,
    CommandHandler,
    DatabaseModel,
    Domain,
    DomainService,
    Entity,
    Event,
    EventHandler,
    EventSourcedRepository,
    ProcessManager,
    Projection,
    Projector,
    Query,
    QueryHandler,
    Repository,
    Subscriber,
    Upcaster,
    ValueObject,
    apply,
    current_domain,
    handle,
    read,
)
from protean.fields import HasMany, Reference, auto, field
from protean.fields import ValueObject as ValueObjectField
from protean.utils import DomainObjects
from protean.utils.class_form import HELD_BY, PENDING_INIT
from protean.utils.reflection import declared_fields, has_fields

pytestmark = pytest.mark.no_test_domain


class Money(ValueObject):
    currency: str | None = None


class Order(Aggregate, stream_category="orders"):
    name: str | None = None
    lines = HasMany("Line")
    total = ValueObjectField("Money")


class Line(Entity, part_of=Order):
    sku: str | None = None


class Customer(Aggregate):
    name: str | None = None
    order = Reference("Order")


class CartOpened(Event, part_of="Cart"):
    cart_id: str | None = None
    name: str | None = None


class Cart(Aggregate, event_sourced=True):
    name: str | None = None

    @apply
    def opened(self, event: CartOpened) -> None:
        self.id = event.cart_id
        self.name = event.name


class PlaceOrder(Command, part_of=Order):
    order_id: str = field(identifier=True)
    name: str | None = None


class OrderPlaced(Event, part_of=Order, version=2):
    order_id: str | None = None
    name: str | None = None


class OrderSummary(Projection):
    order_id: str = auto(identifier=True)
    name: str | None = None


class GetOrderSummary(Query, part_of=OrderSummary):
    order_id: str | None = None


class OrderService(ApplicationService, part_of=Order):
    pass


class PricingBase(DomainService, abstract=True):
    def quote(self) -> None:
        pass


class Pricing(PricingBase, part_of=[Order, Customer]):
    pass


placed_in: list[str] = []


class OrderCommands(CommandHandler, part_of=Order):
    @handle(PlaceOrder)
    def place(self, command: PlaceOrder) -> None:
        order = Order(id=command.order_id, name=command.name)
        order.raise_(OrderPlaced(order_id=order.id, name=order.name))
        current_domain.repository_for(Order).add(order)


class OrderEvents(EventHandler, part_of=Order):
    @handle(OrderPlaced)
    def placed(self, event: OrderPlaced) -> None:
        placed_in.append(event._metadata.headers.type)


class OrderSummaryProjector(Projector, projector_for=OrderSummary, aggregates=[Order]):
    @handle(OrderPlaced)
    def placed(self, event: OrderPlaced) -> None: ...


class OrderQueries(QueryHandler, part_of=OrderSummary):
    @read(GetOrderSummary)
    def get(self, query: GetOrderSummary) -> None: ...


class Fulfillment(ProcessManager):
    order_id: str | None = None

    @handle(OrderPlaced, start=True, correlate="order_id")
    def placed(self, event: OrderPlaced) -> None: ...


class OrderRepository(Repository, part_of=Order, database_type="memory"):
    pass


class OrderModel(DatabaseModel, part_of=Order, database_type="memory"):
    pass


class Payments(Subscriber, broker="default", stream="payments"):
    def __call__(self, payload: dict) -> None: ...


class OrderPlacedV1ToV2(Upcaster, event_type=OrderPlaced, from_version=1, to_version=2):
    def upcast(self, data: dict) -> dict:
        return data


class CartRepository(EventSourcedRepository, part_of=Cart):
    pass


ELEMENTS: list[type] = [
    Money,
    Order,
    Line,
    Customer,
    Cart,
    CartOpened,
    PlaceOrder,
    OrderPlaced,
    OrderSummary,
    GetOrderSummary,
    OrderService,
    Pricing,
    OrderCommands,
    OrderEvents,
    OrderSummaryProjector,
    OrderQueries,
    Fulfillment,
    OrderRepository,
    OrderModel,
    Payments,
    OrderPlacedV1ToV2,
    CartRepository,
]
HANDLERS: list[type] = [
    OrderCommands,
    OrderEvents,
    OrderSummaryProjector,
    OrderQueries,
    Fulfillment,
]
MESSAGES: list[type] = [CartOpened, PlaceOrder, OrderPlaced, GetOrderSummary]


def _options(cls: type) -> dict[str, Any]:
    """Return a copy of ``cls.meta_`` that later writes to its containers leave alone."""
    return {
        name: type(value)(value) if isinstance(value, (list, dict, set)) else value
        for name, value in dict(cls.meta_).items()  # type: ignore[attr-defined]
    }


def _field_names(cls: type) -> list[str]:
    return list(declared_fields(cls)) if has_fields(cls) else []


def _state(cls: type) -> tuple[dict[str, Any], str | None, list[str], list[str]]:
    """Return the options, type string, handler keys and field names of ``cls``."""
    return (
        _options(cls),
        cls.__dict__.get("__type__"),
        sorted(getattr(cls, "_handlers", None) or {}),
        _field_names(cls),
    )


# Taken at import, before any domain registers a class.
OPTIONS_BEFORE = {cls: _options(cls) for cls in ELEMENTS}
FIELD_NAMES_BEFORE = {cls: _field_names(cls) for cls in ELEMENTS}
ATTRIBUTE_NAMES_BEFORE = {cls: set(cls.__dict__) for cls in ELEMENTS}


def _build(name: str) -> Domain:
    domain = Domain(name=name)
    domain.config["command_processing"] = "sync"
    domain.config["event_processing"] = "sync"
    for cls in ELEMENTS:
        domain.register(cls)
    domain.init(traverse=False)
    return domain


@pytest.fixture(autouse=True)
def _reset_calls() -> None:
    placed_in.clear()


@pytest.fixture
def alpha() -> Iterator[Domain]:
    domain = _build("Alpha")
    yield domain
    domain.close()


class TestTheClassesCoverEveryKind:
    def test_each_kind_has_a_class(self) -> None:
        kinds = {cls.element_type for cls in ELEMENTS}  # type: ignore[attr-defined]

        assert kinds == set(DomainObjects)


class TestTheReleasedState:
    def test_meta_matches_the_values_before_registration(self, alpha: Domain) -> None:
        assert Order.meta_.stream_category == "alpha::orders"

        alpha.close()

        for cls in ELEMENTS:
            assert _options(cls) == OPTIONS_BEFORE[cls], cls.__name__

    def test_no_class_keeps_a_holder_or_waits_for_init(self, alpha: Domain) -> None:
        alpha.close()

        for cls in ELEMENTS:
            assert HELD_BY not in cls.__dict__, cls.__name__
            assert PENDING_INIT not in cls.__dict__, cls.__name__

    def test_messages_lose_their_type_string(self, alpha: Domain) -> None:
        assert OrderPlaced.__type__ == "Alpha.OrderPlaced.v2"

        alpha.close()

        for cls in MESSAGES:
            assert "__type__" not in cls.__dict__, cls.__name__

    def test_generated_messages_lose_their_type_string(self, alpha: Domain) -> None:
        generated = [
            cls for cls in alpha._events_and_commands.values() if cls not in MESSAGES
        ]
        assert generated

        alpha.close()

        for cls in generated:
            assert "__type__" not in cls.__dict__, cls.__name__

    def test_handlers_lose_their_handler_map(self, alpha: Domain) -> None:
        assert OrderEvents._handlers

        alpha.close()

        for cls in HANDLERS:
            assert not cls._handlers, cls.__name__

    def test_declared_targets_stay_strings(self, alpha: Domain) -> None:
        assert declared_fields(Order)["lines"].to_cls is Line

        alpha.close()

        assert declared_fields(Order)["lines"].to_cls == "Line"
        assert declared_fields(Order)["total"].value_object_cls == "Money"
        assert declared_fields(Customer)["order"].to_cls == "Order"

    def test_every_class_keeps_its_declared_field_names(self, alpha: Domain) -> None:
        alpha.close()

        for cls in ELEMENTS:
            assert _field_names(cls) == FIELD_NAMES_BEFORE[cls], cls.__name__

    def test_every_class_keeps_only_the_attributes_it_declared(
        self, alpha: Domain
    ) -> None:
        alpha.close()

        for cls in ELEMENTS:
            assert set(cls.__dict__) == ATTRIBUTE_NAMES_BEFORE[cls], cls.__name__

    def test_the_service_loses_the_wrapper_of_an_inherited_method(
        self, alpha: Domain
    ) -> None:
        assert "quote" in Pricing.__dict__

        alpha.close()

        assert "quote" not in Pricing.__dict__

    def test_the_entity_loses_the_reference_registration_added(
        self, alpha: Domain
    ) -> None:
        assert "order" in declared_fields(Line)

        alpha.close()

        assert "order" not in declared_fields(Line)

    def test_a_registry_reset_before_close_still_releases(self, alpha: Domain) -> None:
        alpha._domain_registry._reset()

        alpha.close()

        for cls in ELEMENTS:
            assert HELD_BY not in cls.__dict__, cls.__name__
            assert _options(cls) == OPTIONS_BEFORE[cls], cls.__name__


class TestTheNextDomain:
    def test_uses_its_own_streams_type_strings_and_handler_keys(
        self, alpha: Domain
    ) -> None:
        with alpha.domain_context():
            alpha.process(PlaceOrder(order_id="1", name="Tea"))
        alpha.close()

        beta = _build("Beta")
        try:
            with beta.domain_context():
                beta.process(PlaceOrder(order_id="2", name="Tea"))

            assert Order.meta_.stream_category == "beta::orders"
            assert Cart.meta_.stream_category == "beta::cart"
            for cls in MESSAGES:
                assert cls.__type__.startswith("Beta."), cls.__name__
            for cls in HANDLERS:
                keys = list(cls._handlers)
                assert keys, cls.__name__
                assert all(key.startswith("Beta.") for key in keys), keys
        finally:
            beta.close()

        assert placed_in == ["Alpha.OrderPlaced.v2", "Beta.OrderPlaced.v2"]

    def test_matches_a_domain_that_alone_used_the_classes(self) -> None:
        first = _build("Beta")
        used_only_in_beta = {cls: _state(cls) for cls in ELEMENTS}
        first.close()

        alpha = _build("Alpha")
        with alpha.domain_context():
            alpha.process(PlaceOrder(order_id="1", name="Tea"))
        alpha.close()

        beta = _build("Beta")
        try:
            for cls in ELEMENTS:
                assert _state(cls) == used_only_in_beta[cls], cls.__name__
        finally:
            beta.close()

    def test_saves_and_loads_an_event_sourced_aggregate(self, alpha: Domain) -> None:
        alpha.close()

        beta = _build("Beta")
        try:
            with beta.domain_context():
                cart = Cart(name="new")
                cart.raise_(CartOpened(cart_id=cart.id, name="Tea"))
                beta.repository_for(Cart).add(cart)

                loaded = beta.repository_for(Cart).get(cart.id)

            assert loaded.name == "Tea"
            assert CartOpened.__type__ == "Beta.CartOpened.v1"
        finally:
            beta.close()
