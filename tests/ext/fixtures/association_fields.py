"""Fixture: association field factories resolve to correct Python types."""

from protean import Entity, ValueObject
from protean.fields.association import HasMany, HasOne
from protean.fields.embedded import ValueObject as ValueObjectField


class Address(ValueObject):
    pass


class OrderItem(Entity):
    pass


# HasOne(X) → X | None
ho = HasOne(OrderItem)
reveal_type(
    ho
)  # E: Revealed type is "tests.ext.fixtures.association_fields.OrderItem | None"

# HasMany(X) → list[X]
hm = HasMany(OrderItem)
reveal_type(
    hm
)  # E: Revealed type is "builtins.list[tests.ext.fixtures.association_fields.OrderItem]"

# ValueObject(X) → X | None
vo = ValueObjectField(Address)
reveal_type(
    vo
)  # E: Revealed type is "tests.ext.fixtures.association_fields.Address | None"
