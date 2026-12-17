"""A ``TierPrice`` value object whose ``part_of`` names the ``Line`` entity."""

from protean import ValueObject
from protean.fields import Float


class TierPrice(ValueObject, part_of="Line"):
    amount: Float(required=True)
