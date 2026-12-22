from protean import Aggregate
from protean.fields import HasMany, String


class Order(Aggregate):
    gone = HasMany("Removed")


class Order(Aggregate):  # noqa: F811
    name = String()
