"""A handler takes its stream category from its aggregate as the domain holds it at ``init()``.

A command handler, an event handler, a projector or a process manager registered
before its aggregate, or registered again in a second domain, subscribes to the
aggregate's category in the domain being initialized (#2447).
"""

from dataclasses import dataclass

import pytest

from protean import Domain
from protean.core.aggregate import BaseAggregate
from protean.core.command import BaseCommand
from protean.core.command_handler import BaseCommandHandler
from protean.core.event import BaseEvent
from protean.core.event_handler import BaseEventHandler
from protean.core.process_manager import BaseProcessManager
from protean.core.projection import BaseProjection
from protean.core.projector import BaseProjector, on
from protean.fields import Identifier, String
from protean.utils.mixins import handle

pytestmark = pytest.mark.no_test_domain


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


@pytest.fixture
def elements() -> Elements:
    # Registration changes a class's ``meta_``, so each test gets new classes.
    class Order(BaseAggregate):
        customer = String()

    class PlaceOrder(BaseCommand):
        order_id = Identifier(identifier=True)

    class OrderPlaced(BaseEvent):
        order_id = Identifier()

    class OrderSummary(BaseProjection):
        order_id = Identifier(identifier=True)

    class OrderCommands(BaseCommandHandler):
        @handle(PlaceOrder)
        def place(self, command: PlaceOrder) -> None: ...

    class OrderEvents(BaseEventHandler):
        @handle(OrderPlaced)
        def placed(self, event: OrderPlaced) -> None: ...

    class OrderSummaryProjector(BaseProjector):
        @on(OrderPlaced)
        def placed(self, event: OrderPlaced) -> None: ...

    class Fulfillment(BaseProcessManager):
        order_id = Identifier()

        @handle(OrderPlaced, start=True, correlate="order_id")
        def placed(self, event: OrderPlaced) -> None: ...

    return Elements(
        Order,
        PlaceOrder,
        OrderPlaced,
        OrderSummary,
        OrderCommands,
        OrderEvents,
        OrderSummaryProjector,
        Fulfillment,
    )


def _register_messages(domain: Domain, e: Elements) -> None:
    domain.register(e.place_order, part_of=e.order)
    domain.register(e.order_placed, part_of=e.order)
    domain.register(e.summary)


def _register_handlers(domain: Domain, e: Elements, **category: str) -> None:
    """Register the four handlers. ``category`` sets an explicit category on each."""
    event_opts = {"stream_category": category["value"]} if category else {}
    list_opts = {"stream_categories": [category["value"]]} if category else {}
    domain.register(e.commands, part_of=e.order)
    domain.register(e.events, part_of=e.order, **event_opts)
    domain.register(
        e.projector, projector_for=e.summary, aggregates=[e.order], **list_opts
    )
    domain.register(e.fulfillment, aggregates=[e.order], **list_opts)


def _categories(e: Elements) -> tuple[str, str, list[str], list[str]]:
    return (
        e.commands.meta_.stream_category,
        e.events.meta_.stream_category,
        e.projector.meta_.stream_categories,
        e.fulfillment.meta_.stream_categories,
    )


SHOP_ORDER = ("shop::order:command", "shop::order", ["shop::order"], ["shop::order"])


def test_handlers_registered_before_their_aggregate_take_its_category(
    elements: Elements,
) -> None:
    """Handlers registered before their aggregate subscribe to its category (#2447)."""
    domain = Domain(name="Shop")
    _register_handlers(domain, elements)
    domain.register(elements.order)
    _register_messages(domain, elements)

    domain.init(traverse=False)

    assert _categories(elements) == SHOP_ORDER


def test_handlers_registered_after_their_aggregate_take_its_category(
    elements: Elements,
) -> None:
    domain = Domain(name="Shop")
    domain.register(elements.order)
    _register_messages(domain, elements)
    _register_handlers(domain, elements)

    domain.init(traverse=False)

    assert _categories(elements) == SHOP_ORDER


def test_an_explicit_category_stays_as_set(elements: Elements) -> None:
    domain = Domain(name="Shop")
    _register_handlers(domain, elements, value="audit")
    domain.register(elements.order)
    _register_messages(domain, elements)

    domain.init(traverse=False)

    assert _categories(elements)[1:] == (
        "shop::audit",
        ["shop::audit"],
        ["shop::audit"],
    )


def test_handlers_registered_again_take_the_second_domains_category(
    elements: Elements,
) -> None:
    """Handlers registered in a second domain subscribe to its category (#2447)."""
    alpha = Domain(name="Alpha")
    alpha.register(elements.order)
    _register_messages(alpha, elements)
    _register_handlers(alpha, elements)
    alpha.init(traverse=False)
    alpha.close()

    beta = Domain(name="Beta")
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


def test_a_second_init_keeps_the_categories(elements: Elements) -> None:
    domain = Domain(name="Shop")
    _register_handlers(domain, elements)
    domain.register(elements.order)
    _register_messages(domain, elements)

    domain.init(traverse=False)
    domain.init(traverse=False)

    assert _categories(elements) == SHOP_ORDER


def test_a_class_statement_handler_takes_its_aggregate_category_unless_set() -> None:
    shop = Domain(name="Shop")

    class Order(BaseAggregate):
        customer = String()

    class OrderPlaced(BaseEvent):
        order_id = Identifier()

    class AuditEvents(
        BaseEventHandler, domain=shop, part_of=Order, stream_category="audit"
    ):
        @handle(OrderPlaced)
        def placed(self, event: OrderPlaced) -> None: ...

    class OrderEvents(BaseEventHandler, domain=shop, part_of=Order):
        @handle(OrderPlaced)
        def placed(self, event: OrderPlaced) -> None: ...

    shop.register(Order, stream_category="sales")
    shop.register(OrderPlaced, part_of=Order)
    shop.init(traverse=False)

    assert AuditEvents.meta_.stream_category == "shop::audit"
    assert OrderEvents.meta_.stream_category == "shop::sales"
