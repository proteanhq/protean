from protean import Aggregate


class Order(Aggregate):
    name: str | None = None


class Order(Aggregate):  # noqa: F811
    title: str | None = None
