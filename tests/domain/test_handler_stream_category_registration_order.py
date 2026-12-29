"""At ``init()``, a handler reads its stream category again from an aggregate the domain registered.

A command handler, an event handler, a projector or a process manager registered
before its aggregate subscribes to the aggregate's category. A handler registered
again in a second domain, after the first domain ran ``init()`` and ``close()``,
takes the category the second domain gave the aggregate (#2447). A handler whose
aggregate the domain never registered keeps the category it took at registration.
"""

from collections.abc import Iterator
from dataclasses import dataclass, replace

import pytest

from protean import (
    Aggregate,
    Command,
    CommandHandler,
    Domain,
    Event,
    EventHandler,
    ProcessManager,
    Projection,
    Projector,
)
from protean.core.projector import on
from protean.fields import auto, field
from protean.utils.mixins import handle

pytestmark = pytest.mark.no_test_domain


class Order(Aggregate):
    customer: str | None = None


class PlaceOrder(Command, part_of=Order):
    order_id: str = field(identifier=True)


class OrderPlaced(Event, part_of=Order):
    order_id: str | None = None


class OrderSummary(Projection):
    order_id: str = auto(identifier=True)


class OrderCommands(CommandHandler, part_of=Order):
    @handle(PlaceOrder)
    def place(self, command: PlaceOrder) -> None: ...


class OrderEvents(EventHandler, part_of=Order):
    @handle(OrderPlaced)
    def placed(self, event: OrderPlaced) -> None: ...


class OrderEventsWithAuditCategory(
    EventHandler, part_of=Order, stream_category="audit"
):
    @handle(OrderPlaced)
    def placed(self, event: OrderPlaced) -> None: ...


class OrderSummaryProjector(Projector, projector_for=OrderSummary, aggregates=[Order]):
    @on(OrderPlaced)
    def placed(self, event: OrderPlaced) -> None: ...


class OrderSummaryProjectorWithAuditCategory(
    Projector,
    projector_for=OrderSummary,
    aggregates=[Order],
    stream_categories=["audit"],
):
    @on(OrderPlaced)
    def placed(self, event: OrderPlaced) -> None: ...


class Fulfillment(ProcessManager, aggregates=[Order]):
    order_id: str | None = None

    @handle(OrderPlaced, start=True, correlate="order_id")
    def placed(self, event: OrderPlaced) -> None: ...


class FulfillmentWithAuditCategory(
    ProcessManager, aggregates=[Order], stream_categories=["audit"]
):
    order_id: str | None = None

    @handle(OrderPlaced, start=True, correlate="order_id")
    def placed(self, event: OrderPlaced) -> None: ...


class FulfillmentWithoutAggregates(ProcessManager):
    order_id: str | None = None

    @handle(OrderPlaced, start=True, correlate="order_id")
    def placed(self, event: OrderPlaced) -> None: ...


class SalesOrder(Aggregate, stream_category="sales"):
    customer: str | None = None


class SalesOrderPlaced(Event, part_of=SalesOrder):
    order_id: str | None = None


class SalesAuditEvents(EventHandler, part_of=SalesOrder, stream_category="audit"):
    @handle(SalesOrderPlaced)
    def placed(self, event: SalesOrderPlaced) -> None: ...


class SalesOrderEvents(EventHandler, part_of=SalesOrder):
    @handle(SalesOrderPlaced)
    def placed(self, event: SalesOrderPlaced) -> None: ...


@dataclass
class Elements:
    order: type
    place_order: type
    order_placed: type
    summary: type
    commands: type
    events: type
    projector: type
    fulfillment: type


ELEMENTS = Elements(
    Order,
    PlaceOrder,
    OrderPlaced,
    OrderSummary,
    OrderCommands,
    OrderEvents,
    OrderSummaryProjector,
    Fulfillment,
)

# Every handler but the command handler sets the explicit category ``audit``.
AUDIT_ELEMENTS = replace(
    ELEMENTS,
    events=OrderEventsWithAuditCategory,
    projector=OrderSummaryProjectorWithAuditCategory,
    fulfillment=FulfillmentWithAuditCategory,
)


@pytest.fixture
def elements() -> Elements:
    return ELEMENTS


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


def _register_messages(domain: Domain, e: Elements) -> None:
    domain.register(e.place_order)
    domain.register(e.order_placed)
    domain.register(e.summary)


def _register_handlers(domain: Domain, e: Elements) -> None:
    """Register the four handlers."""
    domain.register(e.commands)
    domain.register(e.events)
    domain.register(e.projector)
    domain.register(e.fulfillment)


def _categories(e: Elements) -> tuple[str, str, list[str], list[str]]:
    return (
        e.commands.meta_.stream_category,
        e.events.meta_.stream_category,
        e.projector.meta_.stream_categories,
        e.fulfillment.meta_.stream_categories,
    )


SHOP_ORDER = ("shop::order:command", "shop::order", ["shop::order"], ["shop::order"])


def test_handlers_registered_before_their_aggregate_take_its_category(
    elements: Elements, domains: list[Domain]
) -> None:
    """Handlers registered before their aggregate subscribe to its category (#2447)."""
    domain = _domain(domains, "Shop")
    _register_handlers(domain, elements)
    domain.register(elements.order)
    _register_messages(domain, elements)

    domain.init(traverse=False)

    assert _categories(elements) == SHOP_ORDER
    with domain.domain_context():
        event = elements.order_placed(order_id="1")
    assert domain._router.handlers_for(event) == {
        elements.events,
        elements.projector,
        elements.fulfillment,
    }


def test_handlers_registered_after_their_aggregate_take_its_category(
    elements: Elements, domains: list[Domain]
) -> None:
    domain = _domain(domains, "Shop")
    domain.register(elements.order)
    _register_messages(domain, elements)
    _register_handlers(domain, elements)

    domain.init(traverse=False)

    assert _categories(elements) == SHOP_ORDER


def test_an_explicit_category_stays_as_set(domains: list[Domain]) -> None:
    domain = _domain(domains, "Shop")
    _register_handlers(domain, AUDIT_ELEMENTS)
    domain.register(AUDIT_ELEMENTS.order)
    _register_messages(domain, AUDIT_ELEMENTS)

    domain.init(traverse=False)

    assert _categories(AUDIT_ELEMENTS)[1:] == (
        "shop::audit",
        ["shop::audit"],
        ["shop::audit"],
    )


def test_handlers_registered_again_take_the_second_domains_category(
    elements: Elements, domains: list[Domain]
) -> None:
    """Handlers registered in a second domain subscribe to its category (#2447)."""
    alpha = _domain(domains, "Alpha")
    alpha.register(elements.order)
    _register_messages(alpha, elements)
    _register_handlers(alpha, elements)
    alpha.init(traverse=False)
    alpha.close()

    beta = _domain(domains, "Beta")
    _register_handlers(beta, elements)
    beta.register(elements.order)
    _register_messages(beta, elements)
    beta.init(traverse=False)

    assert _categories(elements) == (
        "beta::order:command",
        "beta::order",
        ["beta::order"],
        ["beta::order"],
    )


def test_a_second_init_keeps_the_categories(
    elements: Elements, domains: list[Domain]
) -> None:
    domain = _domain(domains, "Shop")
    domain.register(elements.order)
    _register_messages(domain, elements)
    _register_handlers(domain, elements)

    domain.init(traverse=False)
    domain.init(traverse=False)

    assert _categories(elements) == SHOP_ORDER


def test_a_handler_takes_its_aggregate_category_unless_set(
    domains: list[Domain],
) -> None:
    """A handler without a category of its own takes its aggregate's category."""
    shop = _domain(domains, "Shop")
    shop.register(SalesOrder)
    shop.register(SalesOrderPlaced)
    shop.register(SalesAuditEvents)
    shop.register(SalesOrderEvents)
    shop.init(traverse=False)

    assert SalesAuditEvents.meta_.stream_category == "shop::audit"
    assert SalesOrderEvents.meta_.stream_category == "shop::sales"


def test_a_process_manager_without_aggregates_infers_its_categories_on_each_init(
    elements: Elements, domains: list[Domain], monkeypatch: pytest.MonkeyPatch
) -> None:
    """At each ``init()``, a process manager with no ``aggregates`` reads its categories."""
    domain = _domain(domains, "Shop")
    domain.register(elements.order)
    _register_messages(domain, elements)
    domain.register(FulfillmentWithoutAggregates)

    domain.init(traverse=False)
    assert FulfillmentWithoutAggregates.meta_.stream_categories == ["shop::order"]

    monkeypatch.setattr(elements.order.meta_, "stream_category", "shop::sales")
    domain.init(traverse=False)
    assert FulfillmentWithoutAggregates.meta_.stream_categories == ["shop::sales"]


def test_handlers_keep_their_category_when_the_domain_never_registers_the_aggregate(
    elements: Elements, domains: list[Domain]
) -> None:
    domain = _domain(domains, "Shop")
    domain.register(elements.order_placed)
    domain.register(elements.summary)
    domain.register(elements.events)
    domain.register(elements.projector)
    domain.register(elements.fulfillment)

    domain.init(traverse=False)

    assert _categories(elements)[1:] == (
        "shop::order",
        ["shop::order"],
        ["shop::order"],
    )


def test_handlers_keep_their_category_when_another_domain_registers_the_aggregate(
    elements: Elements, domains: list[Domain]
) -> None:
    beta = _domain(domains, "Beta")
    _register_handlers(beta, elements)
    beta.register(elements.order_placed)
    beta.register(elements.place_order)
    beta.register(elements.summary)

    alpha = _domain(domains, "Alpha")
    alpha.register(elements.order)

    beta.init(traverse=False)

    assert _categories(elements) == (
        "order:command",
        "beta::order",
        ["beta::order"],
        ["beta::order"],
    )
