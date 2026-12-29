"""Aggregates that name value objects in annotations, under ``from __future__ import annotations``.

``Address`` is defined below ``Order``. ``Site`` names ``Geo`` from
``vo_cross_module_geo``, which this module does not import. ``Parcel`` names
``Spot``, which this module defines below it and leaves unregistered. ``Depot``
names the entity ``Crate``, defined below it.
"""

from __future__ import annotations

from protean import Aggregate, Entity, ValueObject
from protean.fields import field


class Order(Aggregate):
    shipping_address: Address | None = field(default=None, description="Ship here")


class Address(ValueObject):
    city: str | None = field(max_length=50, default=None)


class Site(Aggregate):
    geo: Geo | None = None  # noqa: F821 - another module defines the name


def declare_an_int_keyed_tag_map() -> tuple[type, type]:
    """Return an aggregate whose ``tags`` field is ``dict[int, Tag]``, and ``Tag``."""

    class Basket(Aggregate):
        tags: dict[int, Tag] = field(default_factory=dict)

    class Tag(ValueObject):
        label: str

    return Basket, Tag


class Parcel(Aggregate):
    spot: Spot | None = None


class Spot(ValueObject):
    label: str


class Depot(Aggregate):
    crate: Crate | None = None


class Crate(Entity, part_of=Depot):
    code: str | None = None


class Consignment(Aggregate):
    address: ConsignmentAddress | None = None


class ConsignmentAddress(ValueObject):
    geo: ConsignmentGeo | None = field(default=None, description="Where to deliver")


class ConsignmentGeo(ValueObject):
    lat: str


class Lodging(Aggregate):
    address: Place | None = field(default=None)


class Place(ValueObject):
    city: str
