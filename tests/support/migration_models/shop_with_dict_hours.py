from protean import Aggregate, Domain

domain = Domain(name="Shop")


class Shop(Aggregate):
    opens: dict[str, int] | None = None
