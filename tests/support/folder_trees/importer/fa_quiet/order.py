from protean import Aggregate


class Order(Aggregate):
    name: str | None = None
