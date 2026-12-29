from protean import Aggregate, Domain, Event

domain = Domain(name="Shop")


class Order(Aggregate):
    name: str | None = None


class Placed(Event, part_of=Order, version=1):
    aaa: str | None = None
    order_id: str | None = None
    qty: int | None = None
