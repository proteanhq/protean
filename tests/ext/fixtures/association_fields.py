"""Fixture: association field factories resolve to correct Python types."""

from protean import Entity
from protean.fields.association import HasMany, HasOne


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
