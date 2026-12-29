"""A ``TierPrice`` value object whose ``part_of`` names the ``Line`` entity."""

from protean import ValueObject


class TierPrice(ValueObject, part_of="Line"):
    amount: float
