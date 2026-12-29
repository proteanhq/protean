"""A second ``Address`` value object in another module, held only by a projection."""

from protean import Projection, ValueObject
from protean.fields import auto


class Address(ValueObject):
    city: str | None = None


class ShippingCard(Projection):
    customer_id: str = auto(identifier=True)
    address: Address | None = None
