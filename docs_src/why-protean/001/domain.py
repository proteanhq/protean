# --8<-- [start:model]
from protean import Aggregate, Domain, Event
from protean.fields import Float, Identifier

domain = Domain(name="Ordering")


class Order(Aggregate):
    customer_id: Identifier(required=True)
    total: Float(required=True)

    def place(self):
        self.raise_(OrderPlaced(order_id=self.id, total=self.total))


class OrderPlaced(Event, part_of=Order):
    order_id: Identifier(required=True)
    total: Float(required=True)


# --8<-- [end:model]
# --8<-- [start:compile]
domain.init()
ir = domain.to_ir()
# --8<-- [end:compile]
