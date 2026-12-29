from protean import Aggregate


class Customer(Aggregate):
    name: str | None = None
