"""An ``Address`` value object that only a projection holds."""

from protean import Projection, ValueObject
from protean.fields import auto


class Address(ValueObject):
    street: str | None = None


class BillingCard(Projection):
    customer_id: str = auto(identifier=True)
    address: Address | None = None
