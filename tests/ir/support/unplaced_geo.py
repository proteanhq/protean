"""Only a projection holds ``ShippingAddress``, which holds a ``Geo`` value object."""

from protean import Projection, ValueObject
from protean.fields import auto


class Geo(ValueObject):
    lat: float | None = None


class ShippingAddress(ValueObject):
    city: str | None = None
    geo: Geo | None = None


class CustomerCard(Projection):
    customer_id: str = auto(identifier=True)
    address: ShippingAddress | None = None
