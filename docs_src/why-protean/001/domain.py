# --8<-- [start:model]
from protean import Aggregate, Domain, Event
from protean.fields import auto

domain = Domain(name="Ordering")


type OrderId = str


class Order(Aggregate):
    order_id: OrderId = auto(identifier=True)
    customer_id: str
    total: float

    def place(self):
        self.raise_(OrderPlaced(order_id=self.order_id, total=self.total))


class OrderPlaced(Event, part_of=Order):
    order_id: OrderId
    total: float


# --8<-- [end:model]
# --8<-- [start:compile]
domain.init()
ir = domain.to_ir()
# --8<-- [end:compile]
