from protean import (
    Aggregate,
    Command,
    Entity,
    Event,
    ProcessManager,
    Projection,
    Query,
    ValueObject,
)
from protean.fields import Auto, Identifier


class Order(Aggregate):
    order_id = Auto(identifier=True)
    ref = Auto()
    customer_id = Identifier()


class Line(Entity):
    line_id = Identifier(identifier=True)


class PlaceOrder(Command):
    order_id = Identifier(identifier=True)


class OrderPlaced(Event):
    order_id = Auto(identifier=True)


class Fulfilment(ProcessManager):
    ticket_id = Identifier(True)


class OrderSummary(Projection):
    order_id = Auto(identifier=True, required=True)


class FindOrder(Query):
    order_id = Identifier(identifier=True)


class Money(ValueObject):
    ref = Auto()
    money_id = Identifier(identifier=True)
