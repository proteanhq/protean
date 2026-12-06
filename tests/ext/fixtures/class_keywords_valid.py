"""Fixture: correct class keywords on each Pydantic kind report no error."""

import enum

from protean import (
    Aggregate,
    Command,
    Entity,
    Event,
    Index,
    ProcessManager,
    Projection,
    Query,
    ValueObject,
)
from protean.domain import Domain
from protean.fields import Identifier, String

domain = Domain(__file__, "TestDomain")


class Order(
    Aggregate,
    domain=domain,
    abstract=False,
    auto_add_id_field=True,
    fact_events=False,
    indexes=(Index("name"),),
    database="default",
    schema_name="orders",
    stream_category="order",
    limit=10,
    suppress_checks=("x",),
    reserved=("y",),
    event_sourced=False,
    deprecated="use Purchase",
):
    name = String()


class LineItem(
    Entity,
    domain=domain,
    abstract=False,
    auto_add_id_field=True,
    indexes=(),
    part_of=Order,
    database="default",
    schema_name="line_items",
    limit=None,
    suppress_checks=(),
    deprecated={"since": "1.0"},
):
    sku = String()


class Money(
    ValueObject,
    domain=domain,
    abstract=False,
    part_of="Order",
    suppress_checks=(),
    deprecated=None,
):
    currency = String()


class PlaceOrder(
    Command,
    domain=domain,
    abstract=False,
    part_of=Order,
    suppress_checks=(),
    version=2,
    superseded_by="PlaceOrderV3",
    lenient=True,
    deprecated=None,
):
    order_id = Identifier()


class OrderPlaced(
    Event,
    domain=domain,
    abstract=False,
    part_of=Shipment,
    published=True,
    suppress_checks=(),
    version=1,
    superseded_by=None,
    lenient=None,
    deprecated=None,
):
    order_id = Identifier()


class OrdersByName(
    Query,
    domain=domain,
    abstract=False,
    part_of="OrderSummary",
    suppress_checks=(),
    deprecated=None,
):
    name = String()


class OrderSummary(
    Projection,
    domain=domain,
    abstract=False,
    cache="default",
    externally_populated=False,
    indexes=(),
    order_by=("name",),
    database="default",
    schema_name="order_summaries",
    limit=100,
    suppress_checks=(),
    deprecated=None,
):
    order_id = Identifier(identifier=True)
    name = String()


class Fulfilment(
    ProcessManager,
    domain=domain,
    abstract=False,
    auto_add_id_field=True,
    stream_category="fulfilment",
    stream_categories=["order"],
    aggregates=[Order],
    sequential_by=None,
    subscription_type="stream",
    subscription_profile=None,
    subscription_config={"batch": 10},
    suppress_checks=(),
    deprecated=None,
):
    order_id = Identifier()


# Defined after ``OrderPlaced`` names it in ``part_of``.
class Shipment(Aggregate):
    carrier = String()


class Color(enum.Enum):
    RED = 1


class Flag(enum.IntFlag, boundary=enum.STRICT):
    A = 1


class NoBases:
    pass
