from protean import Aggregate, Domain, Event

my_domain = Domain(name="MyApp")


class Order(Aggregate):
    status: str


class OrderShipped(Event, part_of=Order, published=True):
    order_id: str
