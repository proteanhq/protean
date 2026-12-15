"""Builders for the ``part_of`` kind tests.

Each builder returns a fresh class with the class keywords it is given, so
each test names its own ``part_of`` target.
"""

from protean import (
    Aggregate,
    ApplicationService,
    Command,
    CommandHandler,
    DatabaseModel,
    Entity,
    Event,
    EventHandler,
    EventSourcedRepository,
    ProcessManager,
    Projection,
    Query,
    QueryHandler,
    Repository,
    ValueObject,
)
from protean.fields import Identifier, String
from protean.utils.mixins import handle


def order_aggregate(**options):
    class Order(Aggregate, **options):
        name: String()

    return Order


def account_es_aggregate(**options):
    class Account(Aggregate, **options):
        name: String()

    return Account


def line_item_entity(**options):
    class LineItem(Entity, **options):
        sku: String()

    return LineItem


def money_value_object(**options):
    class Money(ValueObject, **options):
        amount: String()

    return Money


def order_summary_projection(**options):
    class OrderSummary(Projection, **options):
        order_id: Identifier(identifier=True)
        name: String()

    return OrderSummary


def order_shipped_event(**options):
    class OrderShipped(Event, **options):
        order_id: Identifier()

    return OrderShipped


def fulfillment_process_manager(started_by, **options):
    class Fulfillment(ProcessManager, **options):
        order_id: Identifier()

        @handle(started_by, start=True, correlate="order_id")
        def on_shipped(self, event):
            pass

    return Fulfillment


def value_object(**options):
    class Price(ValueObject, **options):
        amount: String()

    return Price


def application_service(**options):
    class OrderService(ApplicationService, **options):
        pass

    return OrderService


def repository(**options):
    class OrderRepository(Repository, **options):
        pass

    return OrderRepository


def event_sourced_repository(**options):
    class AccountRepository(EventSourcedRepository, **options):
        pass

    return AccountRepository


def command_handler(**options):
    class OrderCommandHandler(CommandHandler, **options):
        pass

    return OrderCommandHandler


def event_handler(**options):
    class OrderEventHandler(EventHandler, **options):
        pass

    return OrderEventHandler


def entity(**options):
    class Note(Entity, **options):
        text: String()

    return Note


def event(**options):
    class OrderPlaced(Event, **options):
        order_id: Identifier()

    return OrderPlaced


def command(**options):
    class PlaceOrder(Command, **options):
        order_id: Identifier()

    return PlaceOrder


def database_model(**options):
    class OrderModel(DatabaseModel, **options):
        @classmethod
        def from_entity(cls, entity):
            return {}

    return OrderModel


def query(**options):
    class GetOrder(Query, **options):
        order_id: Identifier()

    return GetOrder


def query_handler(**options):
    class OrderQueryHandler(QueryHandler, **options):
        pass

    return OrderQueryHandler


def order_process_manager(started_by, **options):
    class Order(ProcessManager, **options):
        order_id: Identifier()

        @handle(started_by, start=True, correlate="order_id")
        def on_shipped(self, event):
            pass

    return Order
