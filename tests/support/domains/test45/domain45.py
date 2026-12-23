"""A domain whose value object declares a list, a dict and a set field.

``protean check`` reports nothing for the value object. It still reports the
aggregate, which has no command handler.
"""

from typing import Any

from protean import Aggregate, Domain, ValueObject

domain = Domain(name="TEST45")


class Shipment(Aggregate):
    carrier: str


class ShippingLabel(ValueObject, part_of=Shipment):
    tags: list[str]
    attributes: dict[str, Any]
    zones: set[str]
