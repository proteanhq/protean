from protean import Aggregate, Domain, Event

domain = Domain(name="Shop")


class Order(Aggregate):
    name: str | None = None


class Placed(Event, part_of=Order, published=True, version=1):
    account_id: str | None = None
    qty: str | None = None
