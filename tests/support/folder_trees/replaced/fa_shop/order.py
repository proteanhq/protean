from protean import Aggregate
from protean.fields import String


class Order(Aggregate):
    name = String()


class Order(Aggregate):  # noqa: F811
    title = String()
