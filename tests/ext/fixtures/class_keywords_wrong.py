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
from protean.fields import field


class Order(Aggregate, stream_categroy="order"):  # E: [call-arg] did you mean
    name: str | None = None


class OrderPlaced(Event, part_off=Order):  # E: [call-arg] did you mean
    order_id: str | None = None


class BadAbstract(Aggregate, abstract="yes"):  # E: [arg-type]
    pass


class BadDomain(Aggregate, domain="shop"):  # E: [arg-type]
    pass


class Frozen(Aggregate, frozen=True):  # E: [call-arg], plus mypy's [misc]
    pass


class Extra(Aggregate, extra="allow"):  # E: [call-arg]
    pass


class Auditable(Aggregate, abstract=True):
    created_by: str | None = None


class Account(Auditable, stream_categroy="account"):  # E: [call-arg]
    holder: str | None = None


class Mixin:
    pass


class Tagged(Mixin, Aggregate, stream_categroy="tagged"):  # E: [call-arg] once
    tag: str | None = None


class Price(ValueObject, part_off=Order):  # E: [call-arg]
    amount: str | None = None


class LineItem(Entity, part_off=Order):  # E: [call-arg]
    sku: str | None = None


class StoredItem(Entity, part_of=Order, database="other"):  # E: [call-arg]
    sku: str | None = None


class PlaceOrder(Command, part_off=Order):  # E: [call-arg]
    order_id: str | None = None


class FindOrder(Query, part_off=Order):  # E: [call-arg]
    order_id: str | None = None


class OrderSummary(Projection, limt=10):  # E: [call-arg]
    order_id: str = field(identifier=True, max_length=50)


class Fulfilment(ProcessManager, stream_categroy="order"):  # E: [call-arg]
    order_id: str | None = None


class OrderRepository(Repository, part_off=Order):  # E: mypy's own [call-arg]
    pass


opts: dict[str, Any] = {"stream_categroy": "hidden"}


class Hidden(Aggregate, **opts):  # No error: mypy's parser drops ``**opts``
    pass
