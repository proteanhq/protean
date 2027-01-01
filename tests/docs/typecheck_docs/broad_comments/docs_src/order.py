from protean import Aggregate


class Order(Aggregate):
    quantity: int


Order(quantity="two")  # type: ignore
