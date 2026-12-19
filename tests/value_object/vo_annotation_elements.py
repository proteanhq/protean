"""Aggregates that name value objects in annotations, under ``from __future__ import annotations``.

``Address`` is defined below ``Order``. ``Site`` names ``Geo`` from
``vo_cross_module_geo``, which this module does not import.
"""

from __future__ import annotations

from protean import Aggregate, ValueObject
from protean.fields import String, field


class Order(Aggregate):
    shipping_address: Address | None = field(default=None, description="Ship here")


class Address(ValueObject):
    city: String(max_length=50)


class Site(Aggregate):
    geo: Geo | None = None  # noqa: F821 - another module defines the name


def declare_an_int_keyed_tag_map() -> tuple[type, type]:
    """Return an aggregate whose ``tags`` field is ``dict[int, Tag]``, and ``Tag``."""

    class Basket(Aggregate):
        tags: dict[int, Tag] = field(default_factory=dict)

    class Tag(ValueObject):
        label: str

    return Basket, Tag
