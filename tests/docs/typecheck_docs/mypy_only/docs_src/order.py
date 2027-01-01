from protean import Aggregate


class Order(Aggregate):
    quantity: int


Order(quantity=1)  # type: ignore[arg-type]
