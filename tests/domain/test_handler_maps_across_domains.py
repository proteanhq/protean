"""A handler class used by one domain and then by another runs in each in turn.

Each domain's ``init()`` rebuilds the class's handler map with its own message
types. The second domain no longer drops its commands and events, or raises for
its queries (#2445).
"""

from collections import defaultdict
from collections.abc import Callable
from uuid import uuid4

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
    Query,
    QueryHandler,
)
from protean.core.projector import on
from protean.fields import auto, field
from protean.utils.globals import current_domain
from protean.utils.mixins import handle, read

calls: defaultdict[str, list[str]] = defaultdict(list)


class Order(Aggregate):
    customer: str | None = None


class PlaceOrder(Command, part_of=Order):
    order_id: str = field(identifier=True)
    customer: str | None = None


class OrderPlaced(Event, part_of=Order):
    order_id: str | None = None
    customer: str | None = None


class OrderSummary(Projection):
    order_id: str = auto(identifier=True)
    customer: str | None = None


class GetOrderSummary(Query, part_of=OrderSummary):
    order_id: str | None = None


class OrderCommands(CommandHandler, part_of=Order):
    @handle(PlaceOrder)
    def place(self, command: PlaceOrder) -> None:
        calls["command_handler"].append(current_domain.name)


class OrderEvents(EventHandler, part_of=Order):
    @handle(OrderPlaced)
    def placed(self, event: OrderPlaced) -> None:
        calls["event_handler"].append(current_domain.name)


class OrderSummaryProjector(Projector, projector_for=OrderSummary, aggregates=[Order]):
    @on(OrderPlaced)
    def placed(self, event: OrderPlaced) -> None:
        calls["projector"].append(current_domain.name)


class Fulfillment(ProcessManager):
    order_id: str | None = None

    @handle(OrderPlaced, start=True, correlate="order_id")
    def placed(self, event: OrderPlaced) -> None:
        calls["process_manager"].append(current_domain.name)
        self.order_id = event.order_id


class OrderSummaryQueries(QueryHandler, part_of=OrderSummary):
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
    domain.register(PlaceOrder)
    domain.register(OrderPlaced)
    domain.register(OrderSummary)
    domain.register(GetOrderSummary)
    domain.register(OrderCommands)
    domain.register(OrderEvents)
    domain.register(OrderSummaryProjector)
    domain.register(Fulfillment)
    domain.register(OrderSummaryQueries)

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
