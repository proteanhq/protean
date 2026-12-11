"""Fixture: wrong class keywords on the Pydantic kinds, reported on the class line."""

from typing import Any

from protean import (
    Aggregate,
    Command,
    Entity,
    Event,
    ProcessManager,
    Projection,
    Query,
    Repository,
    ValueObject,
)
from protean.fields import String


class Order(Aggregate, stream_categroy="order"):  # E: [call-arg] did you mean
    name = String()


class OrderPlaced(Event, part_off=Order):  # E: [call-arg] did you mean
    order_id = String()


class BadAbstract(Aggregate, abstract="yes"):  # E: [arg-type]
    pass


class BadDomain(Aggregate, domain="shop"):  # E: [arg-type]
    pass


class Frozen(Aggregate, frozen=True):  # E: [call-arg], plus mypy's [misc]
    pass


class Extra(Aggregate, extra="allow"):  # E: [call-arg]
    pass


class Auditable(Aggregate, abstract=True):
    created_by = String()


class Account(Auditable, stream_categroy="account"):  # E: [call-arg]
    holder = String()


class Mixin:
    pass


class Tagged(Mixin, Aggregate, stream_categroy="tagged"):  # E: [call-arg] once
    tag = String()


class Price(ValueObject, part_off=Order):  # E: [call-arg]
    amount = String()


class LineItem(Entity, part_off=Order):  # E: [call-arg]
    sku = String()


class StoredItem(Entity, part_of=Order, database="other"):  # E: [call-arg]
    sku = String()


class PlaceOrder(Command, part_off=Order):  # E: [call-arg]
    order_id = String()


class FindOrder(Query, part_off=Order):  # E: [call-arg]
    order_id = String()


class OrderSummary(Projection, limt=10):  # E: [call-arg]
    order_id = String(identifier=True)


class Fulfilment(ProcessManager, stream_categroy="order"):  # E: [call-arg]
    order_id = String()


class OrderRepository(Repository, part_off=Order):  # E: mypy's own [call-arg]
    pass


opts: dict[str, Any] = {"stream_categroy": "hidden"}


class Hidden(Aggregate, **opts):  # No error: mypy's parser drops ``**opts``
    pass
