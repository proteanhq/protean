from protean import Aggregate, DatabaseModel, Domain

domain = Domain(name="Single")


class Order(Aggregate):
    name: str | None = None


class OrderModel(DatabaseModel, part_of=Order):
    pass
