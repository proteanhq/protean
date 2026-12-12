"""A handler class used by one domain and then by another runs in each in turn.

Each domain's ``init()`` rebuilds the class's handler map with its own message
types. The second domain no longer drops its commands and events, or raises for
its queries (#2445).
"""

from collections import defaultdict
from collections.abc import Callable
from uuid import uuid4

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
from protean.core.query import BaseQuery
from protean.core.query_handler import BaseQueryHandler
from protean.fields import Identifier, String
from protean.utils.globals import current_domain
from protean.utils.mixins import handle, read

calls: defaultdict[str, list[str]] = defaultdict(list)


class Order(BaseAggregate):
    customer = String()


class PlaceOrder(BaseCommand):
    order_id = Identifier(identifier=True)
    customer = String()


class OrderPlaced(BaseEvent):
    order_id = Identifier()
    customer = String()


class OrderSummary(BaseProjection):
    order_id = Identifier(identifier=True)
    customer = String()


class GetOrderSummary(BaseQuery):
    order_id = Identifier()


class OrderCommands(BaseCommandHandler):
    @handle(PlaceOrder)
    def place(self, command: PlaceOrder) -> None:
        calls["command_handler"].append(current_domain.name)


class OrderEvents(BaseEventHandler):
    @handle(OrderPlaced)
    def placed(self, event: OrderPlaced) -> None:
        calls["event_handler"].append(current_domain.name)


class OrderSummaryProjector(BaseProjector):
    @on(OrderPlaced)
    def placed(self, event: OrderPlaced) -> None:
        calls["projector"].append(current_domain.name)


class Fulfillment(BaseProcessManager):
    order_id = Identifier()

    @handle(OrderPlaced, start=True, correlate="order_id")
    def placed(self, event: OrderPlaced) -> None:
        calls["process_manager"].append(current_domain.name)
        self.order_id = event.order_id


class OrderSummaryQueries(BaseQueryHandler):
    @read(GetOrderSummary)
    def get(self, query: GetOrderSummary) -> None:
        calls["query_handler"].append(current_domain.name)


@pytest.fixture(autouse=True)
def _reset_calls() -> None:
    calls.clear()


def _place_order() -> None:
    current_domain.process(PlaceOrder(order_id=str(uuid4()), customer="Jane"))


def _save_placed_order() -> None:
    order = Order(customer="Jane")
    order.raise_(OrderPlaced(order_id=order.id, customer=order.customer))
    current_domain.repository_for(Order).add(order)


def _read_order_summary() -> None:
    current_domain.dispatch(GetOrderSummary(order_id=str(uuid4())))


# Each handler kind, the class under test, the action that reaches it, and the
# message type it handles, without the domain name.
HANDLERS: list[tuple[str, type, Callable[[], None], str]] = [
    ("command_handler", OrderCommands, _place_order, "PlaceOrder.v1"),
    ("event_handler", OrderEvents, _save_placed_order, "OrderPlaced.v1"),
    ("projector", OrderSummaryProjector, _save_placed_order, "OrderPlaced.v1"),
    ("process_manager", Fulfillment, _save_placed_order, "OrderPlaced.v1"),
    ("query_handler", OrderSummaryQueries, _read_order_summary, "GetOrderSummary"),
]
KINDS = [kind for kind, *_ in HANDLERS]


def _run_in_domain(name: str, action: Callable[[], None]) -> None:
    domain = Domain(name=name)
    domain.config["command_processing"] = "sync"
    domain.config["event_processing"] = "sync"
    domain.config["message_processing"] = "sync"

    domain.register(Order)
    domain.register(PlaceOrder, part_of=Order)
    domain.register(OrderPlaced, part_of=Order)
    domain.register(OrderSummary)
    domain.register(GetOrderSummary, part_of=OrderSummary)
    domain.register(OrderCommands, part_of=Order)
    domain.register(OrderEvents, part_of=Order)
    domain.register(
        OrderSummaryProjector, projector_for=OrderSummary, aggregates=[Order]
    )
    domain.register(Fulfillment)
    domain.register(OrderSummaryQueries, part_of=OrderSummary)

    try:
        domain.init(traverse=False)
        with domain.domain_context():
            action()
    finally:
        domain.close()


@pytest.mark.no_test_domain
@pytest.mark.parametrize(
    ("kind", "_handler_cls", "action", "_message_type"), HANDLERS, ids=KINDS
)
def test_handler_runs_in_each_domain_it_is_registered_in(
    kind: str, _handler_cls: type, action: Callable[[], None], _message_type: str
) -> None:
    for name in ("Alpha", "Beta", "Beta"):
        _run_in_domain(name, action)

    assert calls[kind] == ["Alpha", "Beta", "Beta"]


@pytest.mark.no_test_domain
@pytest.mark.parametrize(
    ("_kind", "handler_cls", "_action", "message_type"), HANDLERS, ids=KINDS
)
def test_handler_map_holds_only_the_latest_domain_keys(
    _kind: str, handler_cls: type, _action: Callable[[], None], message_type: str
) -> None:
    keys_in_beta: list[set[str]] = []
    _run_in_domain("Alpha", lambda: None)
    _run_in_domain("Beta", lambda: keys_in_beta.append(set(handler_cls._handlers)))

    assert keys_in_beta == [{f"Beta.{message_type}"}]
